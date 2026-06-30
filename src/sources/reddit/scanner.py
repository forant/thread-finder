"""Reddit scanner — finds *threads* (not comments) across configured
subreddits and query terms for a project.
"""
from __future__ import annotations

import sys
from typing import Optional

from ...core.models import Thread
from ...core.project import Project
from ..base import Source, register
from .client import RedditClient, RedditError
from .parser import parse_thread


@register("reddit")
class RedditScanner(Source):
    name = "reddit"
    source_type = "forum"

    def __init__(self, client: Optional[RedditClient] = None):
        self._client = client

    def scan(self, project: Project) -> list[Thread]:
        cfg = project.source_config("reddit")
        if not cfg.get("enabled", True):
            return []

        communities = [c.get("name") for c in cfg.get("communities", []) if c.get("name")]
        query_terms = cfg.get("query_terms", [])
        search = cfg.get("search", {})
        sort = search.get("sort", "new")
        time_filter = search.get("time", "week")
        limit = int(search.get("limit", 25))

        if not communities or not query_terms:
            raise ValueError(
                "Reddit config needs sources.reddit.communities and "
                "sources.reddit.query_terms in the project YAML."
            )

        client = self._client or RedditClient(
            request_delay=float(search.get("request_delay", 1.5))
        )
        mode = "OAuth" if client.authed else "public JSON (rate-limited)"
        print(
            f"[reddit] scanning {len(communities)} subreddits x "
            f"{len(query_terms)} terms via {mode}...",
            file=sys.stderr,
        )

        seen: dict[str, Thread] = {}
        for sub in communities:
            for term in query_terms:
                try:
                    results = client.search(
                        sub, term, sort=sort, time_filter=time_filter, limit=limit
                    )
                except RedditError as exc:
                    print(f"[reddit]   r/{sub} '{term}': {exc}", file=sys.stderr)
                    continue
                for data in results:
                    thread = parse_thread(data)
                    # First hit wins; threads can match multiple terms.
                    seen.setdefault(thread.id, thread)

        print(f"[reddit] found {len(seen)} unique threads.", file=sys.stderr)
        return list(seen.values())
