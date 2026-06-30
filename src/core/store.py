"""Durable review state (SQLite).

Source- and project-agnostic. Holds one row per discovered opportunity plus the
human review lifecycle (new -> seen -> reviewed/acted/dismissed), and powers
cross-run deduplication + resurfacing.

The structured columns are the *durable review state* and the queryable surface
for the CLI/UI. A ``payload`` JSON column stores the full last-seen
:class:`Opportunity` so the digest and UI can render rich detail (comment angle,
score breakdown, risk notes) without bloating the schema.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from .models import Opportunity

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "outputs"
DEFAULT_DB_PATH = OUTPUT_DIR / "thread-finder.db"

# Defaults for "did this change enough to resurface a closed opportunity?"
DEFAULT_RESURFACE = {"score_delta": 2.0, "comment_delta": 10}

# Statuses that hide an opportunity from the default digest/queue once set.
CLOSED_STATUSES = ("reviewed", "acted", "dismissed")

# Structured decision-feedback vocabularies (captured, not yet learned from).
DECISIONS = ("useful", "not_useful", "maybe")
ACTIONS_TAKEN = (
    "no_comment",
    "replied",
    "saved_for_later",
    "ignored",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS opportunities (
    opportunity_id    TEXT PRIMARY KEY,
    stable_source_id  TEXT NOT NULL,
    project_id        TEXT NOT NULL,
    source            TEXT NOT NULL,
    source_context    TEXT,
    url               TEXT,
    title             TEXT,
    status            TEXT NOT NULL DEFAULT 'new',
    first_seen_at     TEXT NOT NULL,
    last_seen_at      TEXT NOT NULL,
    last_score        REAL,
    highest_score     REAL,
    last_num_comments INTEGER,
    detected_intent   TEXT,
    notes             TEXT,
    outcome           TEXT,
    acted_at          TEXT,
    dismissed_at      TEXT,
    resurfaced_reason TEXT,
    -- decision feedback layer --
    decision          TEXT,
    action_taken      TEXT,
    comment_url       TEXT,
    reason_not_useful TEXT,
    feedback_at       TEXT,
    payload           TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_project_stable
    ON opportunities (project_id, stable_source_id);
CREATE INDEX IF NOT EXISTS idx_project_status
    ON opportunities (project_id, status);
"""

# Columns added after first creation; applied as idempotent migrations.
_MIGRATION_COLUMNS = {
    "source_context": "TEXT",
    "decision": "TEXT",
    "action_taken": "TEXT",
    "comment_url": "TEXT",
    "reason_not_useful": "TEXT",
    "feedback_at": "TEXT",
}


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class ScanOutcome:
    """What happened to one opportunity during an ``upsert_scan`` call."""

    opportunity_id: str
    state: str                       # "new" | "updated" | "resurfaced" | "unchanged"
    resurfaced_reason: Optional[str] = None


class ReviewStore:
    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # check_same_thread=False: Streamlit may touch the connection from a
        # different thread across reruns; our access is serialized regardless.
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Add any columns introduced after a DB was first created."""
        have = {r["name"] for r in self.conn.execute("PRAGMA table_info(opportunities)")}
        for col, decl in _MIGRATION_COLUMNS.items():
            if col not in have:
                self.conn.execute(f"ALTER TABLE opportunities ADD COLUMN {col} {decl}")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "ReviewStore":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    # -- ingestion ----------------------------------------------------------
    def upsert_scan(
        self,
        opps: Iterable[Opportunity],
        *,
        resurface: Optional[dict[str, float]] = None,
        now: Optional[str] = None,
    ) -> list[ScanOutcome]:
        """Insert new opportunities, update returning ones, flag resurfacing.

        Deduplication is by ``(project_id, stable_source_id)``: a thread seen in
        a later scan updates the existing row rather than creating a duplicate.
        """
        cfg = {**DEFAULT_RESURFACE, **(resurface or {})}
        ts = now or _utcnow_iso()
        outcomes: list[ScanOutcome] = []

        for opp in opps:
            existing = self.conn.execute(
                "SELECT * FROM opportunities WHERE project_id=? AND stable_source_id=?",
                (opp.project_id, opp.stable_source_id),
            ).fetchone()
            payload = json.dumps(opp.to_dict())

            if existing is None:
                self.conn.execute(
                    """INSERT INTO opportunities (
                        opportunity_id, stable_source_id, project_id, source,
                        source_context, url, title, status, first_seen_at,
                        last_seen_at, last_score, highest_score, last_num_comments,
                        detected_intent, notes, outcome, acted_at, dismissed_at,
                        resurfaced_reason, payload
                    ) VALUES (?,?,?,?,?,?,?, 'new', ?,?,?,?,?,?, '', NULL,
                              NULL, NULL, NULL, ?)""",
                    (
                        opp.id, opp.stable_source_id, opp.project_id, opp.source,
                        opp.source_context, opp.url, opp.title, ts, ts, opp.score,
                        opp.score, opp.num_comments, opp.intent, payload,
                    ),
                )
                outcomes.append(ScanOutcome(opp.id, "new"))
                continue

            # Returning thread: compute resurfacing against the prior snapshot.
            reason = _resurface_reason(existing, opp, cfg)
            resurfaced = bool(reason) and existing["status"] in CLOSED_STATUSES
            highest = max(existing["highest_score"] or 0.0, opp.score)
            self.conn.execute(
                """UPDATE opportunities SET
                       last_seen_at=?, last_score=?, highest_score=?,
                       last_num_comments=?, detected_intent=?, title=?, url=?,
                       source_context=?, resurfaced_reason=?, payload=?
                   WHERE opportunity_id=?""",
                (
                    ts, opp.score, highest, opp.num_comments, opp.intent, opp.title,
                    opp.url, opp.source_context, (reason if resurfaced else None),
                    payload, existing["opportunity_id"],
                ),
            )
            if resurfaced:
                outcomes.append(ScanOutcome(existing["opportunity_id"], "resurfaced", reason))
            elif reason:
                outcomes.append(ScanOutcome(existing["opportunity_id"], "updated", reason))
            else:
                outcomes.append(ScanOutcome(existing["opportunity_id"], "unchanged"))

        self.conn.commit()
        return outcomes

    # -- queries ------------------------------------------------------------
    def get(self, opportunity_id: str) -> Optional[sqlite3.Row]:
        return self.conn.execute(
            "SELECT * FROM opportunities WHERE opportunity_id=?", (opportunity_id,)
        ).fetchone()

    def resolve_id(self, partial: str, project_id: Optional[str] = None) -> Optional[str]:
        """Resolve a full or partial opportunity id to a unique full id.

        Returns None if nothing matches or the partial is ambiguous.
        """
        if project_id:
            rows = self.conn.execute(
                "SELECT opportunity_id FROM opportunities WHERE project_id=?",
                (project_id,),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT opportunity_id FROM opportunities").fetchall()
        ids = [r["opportunity_id"] for r in rows]
        if partial in ids:
            return partial
        matches = [i for i in ids if partial in i]
        return matches[0] if len(matches) == 1 else None

    def list(
        self,
        project_id: str,
        *,
        statuses: Optional[Iterable[str]] = None,
        source: Optional[str] = None,
        min_score: Optional[float] = None,
        search: Optional[str] = None,
        decision: Optional[str] = None,
        action_taken: Optional[str] = None,
        sort: str = "score",
    ) -> list[sqlite3.Row]:
        sql = "SELECT * FROM opportunities WHERE project_id=?"
        args: list[Any] = [project_id]
        if statuses:
            statuses = list(statuses)
            sql += f" AND status IN ({','.join('?' * len(statuses))})"
            args += statuses
        if source and source != "all":
            sql += " AND source=?"
            args.append(source)
        if decision:
            sql += " AND decision=?"
            args.append(decision)
        if action_taken:
            sql += " AND action_taken=?"
            args.append(action_taken)
        if min_score is not None:
            sql += " AND last_score >= ?"
            args.append(min_score)
        if search:
            sql += " AND (LOWER(title) LIKE ? OR LOWER(detected_intent) LIKE ?)"
            like = f"%{search.lower()}%"
            args += [like, like]
        sql += " ORDER BY " + _sort_clause(sort)
        return self.conn.execute(sql, args).fetchall()

    def sources(self, project_id: str) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT source FROM opportunities WHERE project_id=? ORDER BY source",
            (project_id,),
        ).fetchall()
        return [r["source"] for r in rows]

    def counts_by_status(self, project_id: str) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT status, COUNT(*) n FROM opportunities WHERE project_id=? GROUP BY status",
            (project_id,),
        ).fetchall()
        return {r["status"]: r["n"] for r in rows}

    # -- digest selection ---------------------------------------------------
    def digest_opportunities(
        self, project_id: str, *, min_score: float = 0.0
    ) -> list[Opportunity]:
        """Opportunities to include in a digest, with review-state applied.

        Includes ``new`` + ``seen`` + resurfaced rows; excludes
        reviewed/acted/dismissed unless resurfaced. Ordered: new, then
        resurfaced, then seen — each by score descending.
        """
        rows = self.conn.execute(
            "SELECT * FROM opportunities WHERE project_id=?", (project_id,)
        ).fetchall()
        included = [r for r in rows if include_in_digest(r["status"], r["resurfaced_reason"])]
        included = [r for r in included if (r["last_score"] or 0.0) >= min_score]

        rank = {"new": 0, "resurfaced": 1, "seen": 2}

        def bucket(r: sqlite3.Row) -> int:
            if r["resurfaced_reason"]:
                return rank["resurfaced"]
            return rank.get(r["status"], 3)

        included.sort(key=lambda r: (bucket(r), -(r["last_score"] or 0.0)))
        return [row_to_opportunity(r) for r in included]

    def mark_seen(self, opportunity_ids: Iterable[str]) -> None:
        """Transition rows still in 'new' to 'seen' (called after a digest run)."""
        ids = list(opportunity_ids)
        if not ids:
            return
        self.conn.executemany(
            "UPDATE opportunities SET status='seen' WHERE opportunity_id=? AND status='new'",
            [(i,) for i in ids],
        )
        self.conn.commit()

    # -- review mutations ---------------------------------------------------
    def set_status(
        self,
        opportunity_id: str,
        status: str,
        *,
        outcome: Optional[str] = None,
        now: Optional[str] = None,
    ) -> bool:
        ts = now or _utcnow_iso()
        sets = ["status=?"]
        args: list[Any] = [status]
        if status == "acted":
            sets.append("acted_at=?")
            args.append(ts)
            if outcome is not None:
                sets.append("outcome=?")
                args.append(outcome)
        if status == "dismissed":
            sets.append("dismissed_at=?")
            args.append(ts)
        # Moving back out of a closed state clears its resurface flag.
        sets.append("resurfaced_reason=NULL")
        args.append(opportunity_id)
        cur = self.conn.execute(
            f"UPDATE opportunities SET {', '.join(sets)} WHERE opportunity_id=?", args
        )
        self.conn.commit()
        return cur.rowcount > 0

    def add_note(self, opportunity_id: str, note: str) -> bool:
        cur = self.conn.execute(
            "UPDATE opportunities SET notes=? WHERE opportunity_id=?",
            (note, opportunity_id),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def set_outcome(self, opportunity_id: str, outcome: str) -> bool:
        cur = self.conn.execute(
            "UPDATE opportunities SET outcome=? WHERE opportunity_id=?",
            (outcome, opportunity_id),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def reset(self, opportunity_id: str) -> bool:
        cur = self.conn.execute(
            """UPDATE opportunities SET status='new', acted_at=NULL,
               dismissed_at=NULL, outcome=NULL, resurfaced_reason=NULL,
               decision=NULL, action_taken=NULL,
               comment_url=NULL, reason_not_useful=NULL, feedback_at=NULL
               WHERE opportunity_id=?""",
            (opportunity_id,),
        )
        self.conn.commit()
        return cur.rowcount > 0

    # -- decision feedback --------------------------------------------------
    def set_feedback(
        self,
        opportunity_id: str,
        *,
        decision: Optional[str] = None,
        action_taken: Optional[str] = None,
        comment_url: Optional[str] = None,
        reason_not_useful: Optional[str] = None,
        auto_review: bool = True,
        now: Optional[str] = None,
    ) -> bool:
        """Record structured decision feedback. Only provided fields change.

        Captures data only — no automated learning. Recording feedback gently
        moves a still-open item (new/seen) to 'reviewed' so it leaves the queue;
        pass ``auto_review=False`` to suppress that.
        """
        if decision is not None and decision not in DECISIONS:
            raise ValueError(f"decision must be one of {DECISIONS}")
        if action_taken is not None and action_taken not in ACTIONS_TAKEN:
            raise ValueError(f"action_taken must be one of {ACTIONS_TAKEN}")

        fields = {
            "decision": decision,
            "action_taken": action_taken,
            "comment_url": comment_url,
            "reason_not_useful": reason_not_useful,
        }
        provided = {k: v for k, v in fields.items() if v is not None}
        if not provided:
            return False

        sets = [f"{k}=?" for k in provided]
        args: list[Any] = list(provided.values())
        sets.append("feedback_at=?")
        args.append(now or _utcnow_iso())

        if auto_review:
            # Bump new/seen -> reviewed without disturbing acted/dismissed.
            sets.append(
                "status=CASE WHEN status IN ('new','seen') THEN 'reviewed' ELSE status END"
            )
        args.append(opportunity_id)
        cur = self.conn.execute(
            f"UPDATE opportunities SET {', '.join(sets)} WHERE opportunity_id=?", args
        )
        self.conn.commit()
        return cur.rowcount > 0

    # -- aggregates (for digest/UI; captured feedback, not learning) --------
    def outcomes_by(self, project_id: str, field: str) -> list[dict[str, Any]]:
        """Decision/action tallies grouped by a column (e.g. source_context, detected_intent)."""
        if field not in ("source_context", "detected_intent", "source"):
            raise ValueError(f"unsupported group field: {field}")
        def cnt(expr: str) -> str:
            return f"SUM(CASE WHEN {expr} THEN 1 ELSE 0 END)"

        rows = self.conn.execute(
            f"""SELECT {field} AS key,
                       COUNT(*) AS total,
                       {cnt("decision='useful'")} AS useful,
                       {cnt("decision='not_useful'")} AS not_useful,
                       {cnt("decision='maybe'")} AS maybe,
                       {cnt("action_taken='replied'")} AS replied,
                       {cnt("decision IS NOT NULL")} AS reviewed
                FROM opportunities
                WHERE project_id=? AND {field} IS NOT NULL AND {field} != ''
                GROUP BY {field}
                ORDER BY useful DESC, total DESC""",
            (project_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def feedback_summary(self, project_id: str) -> dict[str, Any]:
        """Decision-feedback rollups for the digest/UI (by subreddit, by topic)."""
        return {
            "by_subreddit": self.outcomes_by(project_id, "source_context"),
            "by_intent": self.outcomes_by(project_id, "detected_intent"),
        }


# -- helpers ----------------------------------------------------------------
def include_in_digest(status: str, resurfaced_reason: Optional[str]) -> bool:
    if resurfaced_reason:
        return True
    return status not in CLOSED_STATUSES


def _resurface_reason(
    existing: sqlite3.Row, opp: Opportunity, cfg: dict[str, float]
) -> Optional[str]:
    reasons: list[str] = []
    prev_score = existing["last_score"] or 0.0
    if opp.score - prev_score >= cfg["score_delta"]:
        reasons.append(f"score rose {prev_score:g}→{opp.score:g}")
    prev_comments = existing["last_num_comments"] or 0
    if opp.num_comments - prev_comments >= cfg["comment_delta"]:
        reasons.append(f"comments grew {prev_comments}→{opp.num_comments}")
    prev_intent = existing["detected_intent"]
    if prev_intent and opp.intent != prev_intent and opp.intent != "generic_training":
        reasons.append(f"intent changed {prev_intent}→{opp.intent}")
    return "; ".join(reasons) if reasons else None


def _sort_clause(sort: str) -> str:
    return {
        "score": "last_score DESC",
        "freshness": "first_seen_at DESC",
        "last_seen": "last_seen_at DESC",
        "highest": "highest_score DESC",
    }.get(sort, "last_score DESC")


def row_to_opportunity(row: sqlite3.Row) -> Opportunity:
    """Rebuild a rich :class:`Opportunity` from a stored row.

    Uses the cached ``payload`` for analysis detail and overlays current review
    state (status, resurfaced_reason) from the structured columns.
    """
    payload = json.loads(row["payload"]) if row["payload"] else {}
    opp = Opportunity.from_dict(payload) if payload else _bare_opportunity(row)
    opp.status = row["status"]
    opp.resurfaced_reason = row["resurfaced_reason"]
    # Keep the live signals authoritative (payload could be slightly stale).
    opp.score = row["last_score"] if row["last_score"] is not None else opp.score
    opp.num_comments = row["last_num_comments"] or opp.num_comments
    return opp


def _bare_opportunity(row: sqlite3.Row) -> Opportunity:
    now = datetime.now(timezone.utc)
    return Opportunity(
        id=row["opportunity_id"], source=row["source"], source_type="",
        project_id=row["project_id"], title=row["title"] or "", url=row["url"] or "",
        created_at=now, discovered_at=now, source_context="",
        stable_source_id=row["stable_source_id"],
        score=row["last_score"] or 0.0, intent=row["detected_intent"] or "",
    )
