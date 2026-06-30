"""Stack Exchange scanner — finds questions on the project's topics across one
or more Stack Exchange sites (e.g. Bicycles SE, Fitness SE). An independent
source; threads de-dupe with everything else via their stable id.
"""
from __future__ import annotations

import sys
from typing import Optional

from ...core.models import Thread
from ...core.project import Project
from ..base import Source, register
from .client import StackExchangeClient, StackExchangeError
from .parser import parse_question


@register("stackexchange")
class StackExchangeScanner(Source):
    name = "stackexchange"
    source_type = "qa"

    def __init__(self, client: Optional[StackExchangeClient] = None):
        self._client = client

    def scan(self, project: Project) -> list[Thread]:
        cfg = project.source_config("stackexchange")
        if not cfg.get("enabled", False):
            print("[stackexchange] disabled (set sources.stackexchange.enabled: true).",
                  file=sys.stderr)
            return []

        sites = cfg.get("sites") or ["bicycles"]
        # Reuse the project's topic terms unless overridden.
        terms = cfg.get("query_terms") or project.source_config("reddit").get("query_terms", [])
        pagesize = int(cfg.get("pagesize", 20))
        sort = cfg.get("sort", "creation")
        if not terms:
            raise ValueError("Stack Exchange source needs query terms.")

        client = self._client or StackExchangeClient(
            request_delay=float(cfg.get("request_delay", 0.5))
        )
        print(f"[stackexchange] searching {len(sites)} site(s) x {len(terms)} terms...",
              file=sys.stderr)

        seen: dict[str, Thread] = {}
        for site in sites:
            for term in terms:
                try:
                    payload = client.search(site, term, sort=sort, pagesize=pagesize)
                except StackExchangeError as exc:
                    print(f"[stackexchange]   {site} '{term}': {exc}", file=sys.stderr)
                    continue
                for item in payload.get("items", []):
                    thread = parse_question(item, site)
                    if thread:
                        seen.setdefault(thread.id, thread)

        print(f"[stackexchange] found {len(seen)} questions.", file=sys.stderr)
        return list(seen.values())
