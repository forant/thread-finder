"""Core, source-agnostic data models for the Thread Finder tool.

Nothing in this module is specific to Reddit or to any single project. Source
adapters normalize their raw results into :class:`Thread`; the analysis pipeline
turns a ``Thread`` into a scored :class:`Opportunity`.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse, urlunparse

# Lifecycle states for a tracked opportunity.
STATUSES = ("new", "seen", "reviewed", "acted", "dismissed")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_url(url: str) -> str:
    """Stable, comparable form of a URL (used as a dedup fallback identity)."""
    if not url:
        return ""
    try:
        p = urlparse(url.strip())
    except ValueError:
        return url.strip().lower()
    scheme = (p.scheme or "https").lower()
    netloc = p.netloc.lower()
    path = p.path.rstrip("/") or "/"
    # Drop query + fragment; they rarely change identity for our sources.
    return urlunparse((scheme, netloc, path, "", "", ""))


def community_label(source: str, context: str) -> str:
    """Human label for where a thread lives, per source (not Reddit-specific)."""
    if not context:
        return source
    if source == "reddit":
        return f"r/{context}"
    if source == "stackexchange":
        return f"{context} SE"
    return f"{source} · {context}"


def responses_label(source: str) -> str:
    """What the 'num_comments' count means for this source."""
    return "Answers" if source == "stackexchange" else "Comments"


@dataclass
class Thread:
    """A normalized public discussion item from any source.

    Every source adapter (Reddit, YouTube, StackExchange, ...) is responsible
    for mapping its raw payload onto these fields. The analysis layer only ever
    sees ``Thread`` objects, never raw source JSON.
    """

    id: str                       # globally unique, e.g. "reddit:t3_abc123"
    source: str                   # adapter instance name, e.g. "reddit"
    source_type: str              # broad category, e.g. "forum", "video", "qa"
    source_context: str           # community within the source, e.g. subreddit
    title: str
    url: str
    created_at: datetime
    body: str = ""
    author: Optional[str] = None
    score: int = 0                # upvotes / likes on the source item itself
    num_comments: int = 0
    # Native platform id (e.g. reddit "t3_abc"); falls back to a normalized URL.
    stable_id: str = ""
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        if not self.stable_id:
            self.stable_id = normalize_url(self.url)

    @property
    def age_hours(self) -> float:
        delta = _utcnow() - self.created_at
        return max(delta.total_seconds() / 3600.0, 0.0)

    def age_human(self) -> str:
        h = self.age_hours
        if h < 1:
            return f"{int(h * 60)}m"
        if h < 48:
            return f"{int(h)}h"
        return f"{int(h / 24)}d"

    def text(self) -> str:
        """Combined searchable text used by intent/keyword matching."""
        return f"{self.title}\n{self.body}".strip()


@dataclass
class Opportunity:
    """A scored, actionable opportunity derived from a :class:`Thread`.

    This is the unit the digest renders and the JSON output preserves. Field
    names match the contract in the project spec; analysis-only extras (the
    numeric breakdown, relevance band) are kept alongside.
    """

    # --- identity / provenance ---
    id: str
    source: str
    source_type: str
    project_id: str

    # --- the underlying item ---
    title: str
    url: str
    created_at: datetime
    discovered_at: datetime
    source_context: str            # subreddit / channel / site
    body: str = ""                 # snippet (may be truncated)
    author: Optional[str] = None
    stable_source_id: str = ""     # native id or normalized URL (dedup identity)

    # --- raw source signals (for the digest's "comments/score" column) ---
    source_score: int = 0
    num_comments: int = 0
    age_human: str = ""

    # --- analysis output ---
    score: float = 0.0             # ranking score (higher = better opportunity)
    relevance_score: int = 0       # 1-5 band derived from `score`
    intent: str = "generic_training"
    recommended_action: str = ""   # "worth_replying" | "read_for_context" | "skip"
    comment_angle: str = ""
    reason: str = ""
    risk_notes: str = ""

    # --- transparency: how `score` was built ---
    score_breakdown: list[dict[str, Any]] = field(default_factory=list)

    # --- review-state overlay (populated from the store for digest/UI) ---
    status: str = "new"
    resurfaced_reason: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["created_at"] = self.created_at.isoformat()
        d["discovered_at"] = self.discovered_at.isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Opportunity":
        d = dict(d)
        d["created_at"] = datetime.fromisoformat(d["created_at"])
        d["discovered_at"] = datetime.fromisoformat(d["discovered_at"])
        known = {f.name for f in dataclasses.fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in known})


def make_opportunity(thread: Thread, project_id: str) -> Opportunity:
    """Seed an :class:`Opportunity` from a :class:`Thread` (pre-analysis)."""
    snippet = thread.body.strip().replace("\n", " ")
    if len(snippet) > 280:
        snippet = snippet[:277] + "..."
    return Opportunity(
        id=thread.id,
        source=thread.source,
        source_type=thread.source_type,
        project_id=project_id,
        title=thread.title,
        url=thread.url,
        created_at=thread.created_at,
        discovered_at=_utcnow(),
        source_context=thread.source_context,
        body=snippet,
        author=thread.author,
        stable_source_id=thread.stable_id,
        source_score=thread.score,
        num_comments=thread.num_comments,
        age_human=thread.age_human(),
    )
