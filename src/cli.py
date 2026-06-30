"""Thread Finder CLI.

Commands:
    scan <source> --project <id>     discover, score, and persist opportunities
    digest --project <id>            render markdown + JSON digest from review state
    status list --project <id>       browse tracked opportunities
    status mark-reviewed <id>        review-state transitions
    status mark-acted <id> [--outcome ...]
    status dismiss <id>
    status note <id> "..."
    status reset <id>
    projects | sources               list configured projects / source adapters

Discovery only — nothing here posts, comments, or messages anyone.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .core import digest as digest_mod
from .core.models import Thread
from .core.project import Project, PROJECT_CONFIG_DIR, list_projects, load_project
from .core.scoring import analyze
from .core.store import DEFAULT_DB_PATH, OUTPUT_DIR, ReviewStore
from . import sources  # noqa: F401  (registers adapters)
from .sources.base import available_sources, get_source


def _now() -> datetime:
    return datetime.now(timezone.utc)


def load_sample_threads(project: Project) -> list[Thread]:
    """Built-in example threads for `--sample` mode (no network/credentials).

    Reads config/projects/<id>.samples.json. Ages are relative to now so the
    recency signal behaves like a live scan.
    """
    path = PROJECT_CONFIG_DIR / f"{project.id}.samples.json"
    if not path.exists():
        raise FileNotFoundError(
            f"No sample fixture for '{project.id}' at {path}. "
            f"Create one to use --sample, or run a real scan with credentials."
        )
    data = json.loads(path.read_text())
    now = _now()
    threads: list[Thread] = []
    for t in data.get("threads", []):
        sub = t["subreddit"]
        threads.append(Thread(
            id=f"reddit:{t['id']}",
            source="reddit",
            source_type="forum",
            source_context=sub,
            title=t["title"],
            url=f"https://www.reddit.com/r/{sub}/comments/{t['id']}/",
            created_at=now - timedelta(hours=float(t.get("age_hours", 12))),
            body=t.get("body", ""),
            author=t.get("author", "sample_user"),
            score=int(t.get("score", 0)),
            num_comments=int(t.get("num_comments", 0)),
            stable_id=t["id"],
        ))
    return threads


def _store(args: argparse.Namespace) -> ReviewStore:
    return ReviewStore(getattr(args, "db", None) or DEFAULT_DB_PATH)


# -- shared building blocks -------------------------------------------------
# Score at/above which an opportunity counts as "high-score" in summaries.
HIGH_SCORE = 4.0


def _gather_threads(project, source, *, sample=False, limit=None, time=None):
    """Get candidate threads — from built-in samples or the live source."""
    if sample:
        threads = load_sample_threads(project)
        print(f"[sample] using {len(threads)} built-in example threads "
              f"(no network / no credentials).", file=sys.stderr)
        return threads
    src_cfg = project.config.setdefault("sources", {}).setdefault(source.name, {})
    search = src_cfg.setdefault("search", {})
    if limit is not None:
        search["limit"] = limit
    if time is not None:
        search["time"] = time
    return source.scan(project)


def _scan_into_store(project, source, store, *, sample=False, limit=None, time=None):
    """Gather threads, score, and upsert into the store. Returns outcomes."""
    threads = _gather_threads(project, source, sample=sample, limit=limit, time=time)
    opps = [analyze(t, project) for t in threads]
    return store.upsert_scan(opps, resurface=project.config.get("resurface"))


def _build_digest(project, store, *, min_score=None):
    """Render the digest from review state. Returns (opps, md_path, json_path)."""
    if min_score is None:
        min_score = project.config.get("digest", {}).get("min_score", 0.0)
    opps = store.digest_opportunities(project.id, min_score=min_score)
    summary = store.feedback_summary(project.id)
    md_path, json_path = digest_mod.write_digest(
        opps, project, OUTPUT_DIR, _now(), feedback_summary=summary
    )
    store.mark_seen([o.id for o in opps if o.status == "new"])
    return opps, md_path, json_path


def _print_scan_tally(project, outcomes) -> None:
    tally: dict[str, int] = {}
    for o in outcomes:
        tally[o.state] = tally.get(o.state, 0) + 1
    print(f"\n{project.name}: processed {len(outcomes)} threads", file=sys.stderr)
    for state in ("new", "resurfaced", "updated", "unchanged"):
        if tally.get(state):
            print(f"  {tally[state]:>3}  {state}", file=sys.stderr)
    for o in outcomes:
        if o.state == "resurfaced":
            print(f"  ♻️  {o.opportunity_id}: {o.resurfaced_reason}", file=sys.stderr)


# -- scan -------------------------------------------------------------------
def cmd_scan(args: argparse.Namespace) -> int:
    project = load_project(args.project)
    source = get_source(args.source)
    store = _store(args)
    outcomes = _scan_into_store(project, source, store, sample=args.sample,
                                limit=args.limit, time=args.time)
    _print_scan_tally(project, outcomes)
    print(f"\nReview state -> {store.db_path}", file=sys.stderr)
    print(f"Next: `digest --project {project.id}` or `streamlit run app.py`", file=sys.stderr)
    store.close()
    return 0


# -- digest -----------------------------------------------------------------
def cmd_digest(args: argparse.Namespace) -> int:
    project = load_project(args.project)
    store = _store(args)
    opps, md_path, json_path = _build_digest(project, store, min_score=args.min_score)
    store.close()

    print(f"Markdown digest: {md_path}")
    print(f"JSON digest:     {json_path}")
    print(f"Surfaced {len(opps)} opportunities "
          f"({sum(1 for o in opps if o.status == 'new')} new, "
          f"{sum(1 for o in opps if o.resurfaced_reason)} resurfaced).")
    return 0


# -- daily (scan + digest + summary) ----------------------------------------
def cmd_daily(args: argparse.Namespace) -> int:
    project = load_project(args.project)
    source = get_source(args.source)
    store = _store(args)

    outcomes = _scan_into_store(project, source, store, sample=args.sample,
                                limit=args.limit, time=args.time)
    _print_scan_tally(project, outcomes)

    opps, md_path, json_path = _build_digest(project, store, min_score=args.min_score)
    db_path = store.db_path
    store.close()

    n_new = sum(1 for o in opps if o.status == "new")
    n_resurfaced = sum(1 for o in opps if o.resurfaced_reason)
    n_high = sum(1 for o in opps if o.score >= HIGH_SCORE)
    n_reply = sum(1 for o in opps if o.recommended_action == "worth_replying")

    print("\n" + "=" * 56)
    print(f"  Daily review — {project.name}")
    print("=" * 56)
    print(f"  Markdown digest : {md_path}")
    print(f"  JSON digest     : {json_path}")
    print("\n  Review in the browser:")
    print("      streamlit run app.py")
    print("\n  Summary (this digest):")
    print(f"      🆕 new threads               {n_new}")
    print(f"      ♻️  resurfaced threads        {n_resurfaced}")
    print(f"      ⭐ high relevance (≥{HIGH_SCORE:g})     {n_high}")
    print(f"      💬 worth replying            {n_reply}")
    print(f"      🗄  review DB                 {db_path}")
    print("=" * 56)
    return 0


# -- status -----------------------------------------------------------------
def cmd_status_list(args: argparse.Namespace) -> int:
    store = _store(args)
    rows = store.list(
        args.project,
        statuses=args.status or None,
        source=args.source,
        min_score=args.min_score,
        search=args.search,
        decision=getattr(args, "decision", None),
        action_taken=getattr(args, "action", None),
        sort=args.sort,
    )
    if not rows:
        print("(no matching opportunities — run a scan first?)", file=sys.stderr)
        store.close()
        return 0
    counts = store.counts_by_status(args.project)
    print(f"{args.project}: {len(rows)} shown  |  " +
          "  ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    print(f"{'STATUS':<10} {'SCORE':>5} {'INTENT':<22} {'SUB':<12} ID")
    for r in rows:
        short = r["opportunity_id"].split(":", 1)[-1]
        print(f"{r['status']:<10} {r['last_score'] or 0:>5} "
              f"{(r['detected_intent'] or ''):<22} "
              f"{(r['source_context'] or ''):<12} {short}")
        print(f"           {r['title'][:88]}")
        fb = _feedback_line(r)
        if fb:
            print(f"           {fb}")
        if r["resurfaced_reason"]:
            print(f"           ♻️  {r['resurfaced_reason']}")
        if r["notes"]:
            print(f"           📝 {r['notes']}")
    store.close()
    return 0


def _feedback_line(r) -> str:
    bits = []
    if r["decision"]:
        bits.append({"useful": "👍 useful", "not_useful": "👎 not useful",
                     "maybe": "🤔 maybe"}.get(r["decision"], r["decision"]))
    if r["action_taken"]:
        bits.append(r["action_taken"])
    return "  ·  ".join(bits)


def cmd_status_stats(args: argparse.Namespace) -> int:
    store = _store(args)
    summary = store.feedback_summary(args.project)
    _print_outcomes("Past outcomes by subreddit", summary["by_subreddit"])
    _print_outcomes("Past outcomes by topic", summary["by_intent"])
    store.close()
    return 0


def _print_outcomes(title: str, rows: list) -> None:
    scored = [r for r in rows if (r.get("reviewed") or 0) > 0]
    print(f"\n{title}:")
    if not scored:
        print("  (no decisions recorded yet)")
        return
    print(f"  {'KEY':<22} {'rev':>4} {'👍':>4} {'👎':>4} {'🤔':>4} {'💬':>4}")
    for r in scored[:15]:
        print(f"  {str(r['key'])[:22]:<22} {r['reviewed']:>4} {r['useful']:>4} "
              f"{r['not_useful']:>4} {r['maybe']:>4} {r['replied']:>4}")


def _mutate(args: argparse.Namespace, fn_name: str, *fn_args) -> int:
    store = _store(args)
    full = store.resolve_id(args.id, getattr(args, "project", None))
    if not full:
        print(f"No unique opportunity matches '{args.id}'.", file=sys.stderr)
        store.close()
        return 1
    ok = getattr(store, fn_name)(full, *fn_args)
    store.close()
    if ok:
        print(f"{fn_name} -> {full}")
        return 0
    print(f"Failed: {fn_name} on {full}", file=sys.stderr)
    return 1


def cmd_mark_reviewed(args):
    return _mutate(args, "set_status", "reviewed")


def cmd_mark_acted(args):
    store = _store(args)
    full = store.resolve_id(args.id, getattr(args, "project", None))
    if not full:
        print(f"No unique opportunity matches '{args.id}'.", file=sys.stderr)
        store.close()
        return 1
    store.set_status(full, "acted", outcome=args.outcome)
    store.close()
    print(f"mark-acted -> {full}" + (f" (outcome: {args.outcome})" if args.outcome else ""))
    return 0


def cmd_dismiss(args):
    return _mutate(args, "set_status", "dismissed")


def cmd_note(args):
    return _mutate(args, "add_note", args.text)


def cmd_reset(args):
    return _mutate(args, "reset")


def cmd_feedback(args):
    store = _store(args)
    full = store.resolve_id(args.id, getattr(args, "project", None))
    if not full:
        print(f"No unique opportunity matches '{args.id}'.", file=sys.stderr)
        store.close()
        return 1
    try:
        ok = store.set_feedback(
            full,
            decision=args.decision,
            action_taken=args.action,
            comment_url=args.comment_url,
            reason_not_useful=args.reason_not_useful,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        store.close()
        return 1
    store.close()
    if not ok:
        print("Nothing to record — pass at least one feedback field.", file=sys.stderr)
        return 1
    print(f"feedback -> {full}")
    return 0


# -- misc -------------------------------------------------------------------
def cmd_projects(_: argparse.Namespace) -> int:
    for pid in list_projects():
        print(pid)
    return 0


def cmd_sources(_: argparse.Namespace) -> int:
    for name in available_sources():
        print(name)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thread-finder",
        description="Discover public opportunities for a product (discovery only).",
    )
    parser.add_argument("--db", default=None, help="path to the review-state SQLite db")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="discover, score, and persist opportunities")
    p_scan.add_argument("source", choices=available_sources())
    p_scan.add_argument("--project", required=True)
    p_scan.add_argument("--limit", type=int, default=None)
    p_scan.add_argument("--time", default=None,
                        choices=["hour", "day", "week", "month", "year", "all"])
    p_scan.add_argument("--sample", action="store_true",
                        help="use built-in example threads (no network/credentials)")
    p_scan.set_defaults(func=cmd_scan)

    p_digest = sub.add_parser("digest", help="render markdown + JSON digest")
    p_digest.add_argument("--project", required=True)
    p_digest.add_argument("--min-score", type=float, default=None, dest="min_score")
    p_digest.set_defaults(func=cmd_digest)

    p_daily = sub.add_parser(
        "daily", help="scan + digest + summary in one go (Reddit)")
    p_daily.add_argument("--project", required=True)
    p_daily.add_argument("--source", default="reddit", choices=available_sources())
    p_daily.add_argument("--limit", type=int, default=None)
    p_daily.add_argument("--time", default=None,
                        choices=["hour", "day", "week", "month", "year", "all"])
    p_daily.add_argument("--min-score", type=float, default=None, dest="min_score")
    p_daily.add_argument("--sample", action="store_true",
                        help="use built-in example threads (no network/credentials)")
    p_daily.set_defaults(func=cmd_daily)

    p_status = sub.add_parser("status", help="review-queue commands")
    ss = p_status.add_subparsers(dest="status_command", required=True)

    sl = ss.add_parser("list", help="list tracked opportunities")
    sl.add_argument("--project", required=True)
    sl.add_argument("--status", action="append",
                    choices=["new", "seen", "reviewed", "acted", "dismissed"],
                    help="filter by status (repeatable)")
    sl.add_argument("--source", default=None)
    sl.add_argument("--min-score", type=float, default=None, dest="min_score")
    sl.add_argument("--search", default=None)
    sl.add_argument("--decision", default=None,
                    choices=["useful", "not_useful", "maybe"])
    sl.add_argument("--action", default=None,
                    choices=["no_comment", "replied", "saved_for_later", "ignored"])
    sl.add_argument("--sort", default="score",
                    choices=["score", "freshness", "last_seen", "highest"])
    sl.set_defaults(func=cmd_status_list)

    sstats = ss.add_parser("stats", help="show captured decision-feedback outcomes")
    sstats.add_argument("--project", required=True)
    sstats.set_defaults(func=cmd_status_stats)

    p_fb = ss.add_parser("feedback", help="record structured decision feedback")
    p_fb.add_argument("id")
    p_fb.add_argument("--project", default=None)
    p_fb.add_argument("--decision", default=None,
                      choices=["useful", "not_useful", "maybe"])
    p_fb.add_argument("--action", default=None,
                      choices=["no_comment", "replied", "saved_for_later", "ignored"])
    p_fb.add_argument("--comment-url", default=None, dest="comment_url")
    p_fb.add_argument("--reason-not-useful", default=None, dest="reason_not_useful")
    p_fb.set_defaults(func=cmd_feedback)

    for name, fn, helptext in [
        ("mark-reviewed", cmd_mark_reviewed, "mark an opportunity reviewed"),
        ("dismiss", cmd_dismiss, "dismiss an opportunity"),
        ("reset", cmd_reset, "reset an opportunity back to 'new'"),
    ]:
        p = ss.add_parser(name, help=helptext)
        p.add_argument("id", help="opportunity id (full or unique partial)")
        p.add_argument("--project", default=None, help="scope id resolution to a project")
        p.set_defaults(func=fn)

    p_acted = ss.add_parser("mark-acted", help="mark an opportunity acted")
    p_acted.add_argument("id")
    p_acted.add_argument("--project", default=None)
    p_acted.add_argument("--outcome", default=None, help="optional outcome note")
    p_acted.set_defaults(func=cmd_mark_acted)

    p_note = ss.add_parser("note", help="set notes on an opportunity")
    p_note.add_argument("id")
    p_note.add_argument("text")
    p_note.add_argument("--project", default=None)
    p_note.set_defaults(func=cmd_note)

    sub.add_parser("projects", help="list configured projects").set_defaults(func=cmd_projects)
    sub.add_parser("sources", help="list registered sources").set_defaults(func=cmd_sources)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
