"""Normalize raw Reddit ``t3`` objects into core :class:`Thread` objects."""
from __future__ import annotations

import html
from datetime import datetime, timezone
from typing import Any

from ...core.models import Thread


def parse_thread(data: dict[str, Any]) -> Thread:
    fullname = data.get("name") or f"t3_{data.get('id', '')}"
    permalink = data.get("permalink", "")
    url = f"https://www.reddit.com{permalink}" if permalink else data.get("url", "")
    created = datetime.fromtimestamp(
        float(data.get("created_utc", 0)), tz=timezone.utc
    )
    body = data.get("selftext", "") or ""
    # Reddit double-escapes entities in some fields.
    body = html.unescape(body)
    title = html.unescape(data.get("title", ""))
    return Thread(
        id=f"reddit:{fullname}",
        source="reddit",
        source_type="forum",
        source_context=data.get("subreddit", ""),
        title=title,
        url=url,
        created_at=created,
        body=body,
        author=data.get("author"),
        score=int(data.get("score", 0) or 0),
        num_comments=int(data.get("num_comments", 0) or 0),
        stable_id=fullname,  # reddit "t3_..." fullname is a durable id
        raw=data,
    )
