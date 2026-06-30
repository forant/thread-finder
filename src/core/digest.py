"""Digest rendering — markdown (for human review) and JSON (full objects).

Source-agnostic: it renders :class:`Opportunity` objects regardless of where
they came from.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

from .models import Opportunity, community_label, responses_label
from .project import Project

_ACTION_LABELS = {
    "worth_replying": "💬 Worth replying",
    "read_for_context": "👀 Read for context",
    "skip": "🚫 Skip",
}


def sort_opportunities(opps: Iterable[Opportunity]) -> list[Opportunity]:
    return sorted(
        opps,
        key=lambda o: (o.score, o.relevance_score, -o.num_comments),
        reverse=True,
    )


_STATUS_BADGE = {
    "new": "🆕 NEW",
    "seen": "👁 SEEN",
    "reviewed": "✔ REVIEWED",
    "acted": "🚀 ACTED",
    "dismissed": "🗑 DISMISSED",
}


def render_markdown(
    opps: list[Opportunity],
    project: Project,
    generated_at: datetime,
    feedback_summary: Optional[dict] = None,
) -> str:
    """Render the digest. ``opps`` are assumed pre-filtered and pre-ordered by
    the caller (the review store decides inclusion + ordering)."""
    ranked = opps
    n_new = sum(1 for o in ranked if o.status == "new")
    n_resurfaced = sum(1 for o in ranked if o.resurfaced_reason)
    lines: list[str] = []
    lines.append(f"# Thread Finder digest — {project.name}")
    lines.append("")
    lines.append(f"- **Generated:** {generated_at.strftime('%Y-%m-%d %H:%M UTC')}")
    lines.append(f"- **Topic profile:** {project.name}")
    lines.append(f"- **Threads surfaced:** {len(ranked)} "
                 f"({n_new} new, {n_resurfaced} resurfaced)")
    lines.append(f"- **Sources:** {', '.join(sorted({o.source for o in opps})) or '—'}")
    lines.append("")
    lines.append("> Discovery only. No auto-posting. Review and participate manually.")
    lines.append("> Dismissed/acted/reviewed items are hidden unless materially changed.")
    lines.append("")

    if feedback_summary:
        lines += _render_feedback_summary(feedback_summary)

    if not ranked:
        lines.append("## Top opportunities")
        lines.append("")
        lines.append("_No new or resurfaced opportunities this run._")
        return "\n".join(lines) + "\n"

    lines.append("## Top opportunities")
    lines.append("")
    for i, o in enumerate(ranked, 1):
        action = _ACTION_LABELS.get(o.recommended_action, o.recommended_action)
        badge = _STATUS_BADGE.get(o.status, o.status)
        lines.append(f"### {i}. {badge} — {o.title}")
        lines.append("")
        if o.resurfaced_reason:
            lines.append(f"- **♻️ Resurfaced:** {o.resurfaced_reason}")
        lines.append(f"- **Source:** {community_label(o.source, o.source_context)}")
        lines.append(f"- **URL:** {o.url}")
        lines.append(f"- **Age:** {o.age_human}  |  **{responses_label(o.source)}:** "
                     f"{o.num_comments}  |  **Votes:** {o.source_score}")
        lines.append(f"- **Detected topic:** `{o.intent}`")
        lines.append(f"- **Relevance:** {'★' * o.relevance_score}{'☆' * (5 - o.relevance_score)} ({o.relevance_score}/5)  |  **Score:** {o.score}")
        lines.append(f"- **Suggestion:** {action}")
        lines.append(f"- **Reply angle:** {o.comment_angle}")
        lines.append(f"- **Why:** {o.reason}")
        if o.risk_notes:
            lines.append(f"- **Notes:** {o.risk_notes}")
        lines.append("")
    return "\n".join(lines) + "\n"


def _render_feedback_summary(summary: dict) -> list[str]:
    """Render the 'what's worked so far' section from captured decision feedback."""
    by_sub = summary.get("by_subreddit", [])
    by_intent = summary.get("by_intent", [])
    reviewed = sum(r.get("reviewed", 0) or 0 for r in by_sub)

    lines = ["## Feedback so far"]
    if not reviewed:
        lines.append("")
        lines.append("_No decision feedback recorded yet — mark a few threads "
                     "useful/not-useful to start building signal._")
        lines.append("")
        return lines
    lines.append("")
    lines.append(f"Based on **{reviewed}** reviewed threads with recorded decisions.")
    lines.append("")

    def outcome_table(title: str, rows: list[dict], key_label: str) -> list[str]:
        scored = [r for r in rows if (r.get("reviewed") or 0) > 0]
        if not scored:
            return []
        out = [f"**Past outcomes by {title}**", "",
               f"| {key_label} | reviewed | 👍 useful | 👎 not useful | 🤔 maybe | 💬 replied |",
               "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for r in scored[:12]:
            out.append(
                f"| {r['key']} | {r.get('reviewed', 0)} | {r.get('useful', 0)} | "
                f"{r.get('not_useful', 0)} | {r.get('maybe', 0)} | "
                f"{r.get('replied', 0)} |"
            )
        out.append("")
        return out

    lines += outcome_table("subreddit", by_sub, "subreddit")
    lines += outcome_table("topic", by_intent, "topic")
    return lines


def write_digest(
    opps: list[Opportunity],
    project: Project,
    out_dir: Path,
    generated_at: datetime,
    feedback_summary: Optional[dict] = None,
) -> tuple[Path, Path]:
    """Write markdown + JSON digests. ``opps`` are pre-filtered/pre-ordered."""
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = generated_at.strftime("%Y-%m-%d")
    base = f"{project.id}-{stamp}"

    md_path = out_dir / f"{base}.md"
    md_path.write_text(render_markdown(opps, project, generated_at, feedback_summary))

    json_path = out_dir / f"{base}.json"
    payload = {
        "project": project.id,
        "generated_at": generated_at.isoformat(),
        "count": len(opps),
        "feedback_summary": feedback_summary or {},
        "opportunities": [o.to_dict() for o in opps],
    }
    json_path.write_text(json.dumps(payload, indent=2))
    return md_path, json_path
