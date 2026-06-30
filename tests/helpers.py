"""Shared test helpers."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Make `src` importable when tests run from anywhere.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.core.models import Thread  # noqa: E402


def make_thread(
    title: str,
    *,
    body: str = "",
    subreddit: str = "Zwift",
    num_comments: int = 3,
    score: int = 10,
    age_hours: float = 2.0,
) -> Thread:
    created = datetime.now(timezone.utc) - timedelta(hours=age_hours)
    return Thread(
        id=f"reddit:t3_test_{abs(hash((title, subreddit))) % 10_000}",
        source="reddit",
        source_type="forum",
        source_context=subreddit,
        title=title,
        url="https://www.reddit.com/r/test/comments/x/",
        created_at=created,
        body=body,
        author="tester",
        score=score,
        num_comments=num_comments,
    )
