"""Normalize Stack Exchange question items into :class:`Thread` objects.

Stack Exchange returns full metadata (creation date, score, answer count), so
unlike web-search discovery these threads are metadata-complete and score on the
same footing as Reddit threads. We treat the **answer count** as the "responses"
signal (the crowdedness proxy).
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any, Optional

from ...core.models import Thread

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return html.unescape(_TAG_RE.sub(" ", text or "")).strip()


def parse_question(item: dict[str, Any], site: str) -> Optional[Thread]:
    qid = item.get("question_id")
    if qid is None:
        return None
    created = datetime.fromtimestamp(
        float(item.get("creation_date", 0)), tz=timezone.utc
    )
    title = html.unescape(item.get("title", "") or "")
    body = _strip_html(item.get("body", ""))[:1000]
    owner = (item.get("owner") or {}).get("display_name")
    # site is the api_site_parameter (e.g. "bicycles", "fitness").
    stable_id = f"{site}:q{qid}"
    return Thread(
        id=f"stackexchange:{stable_id}",
        source="stackexchange",
        source_type="qa",
        source_context=site,
        title=title,
        url=item.get("link", ""),
        created_at=created,
        body=body,
        author=owner,
        score=int(item.get("score", 0) or 0),
        num_comments=int(item.get("answer_count", 0) or 0),  # answers ≈ responses
        stable_id=stable_id,
        raw=item,
    )
