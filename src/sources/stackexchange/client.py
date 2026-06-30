"""Thin client for the Stack Exchange API v2.3 (stdlib only).

Open, official API — no key required for light use (≈300 requests/day per IP;
~10,000/day with a free key). Set ``STACKEXCHANGE_KEY`` to use a key. Read-only.

Responses are always gzip-encoded, so we decompress explicitly.
"""
from __future__ import annotations

import gzip
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

BASE = "https://api.stackexchange.com/2.3"
# A filter that includes question bodies (default filters omit them). This is the
# stable built-in "withbody" filter id published by Stack Exchange.
WITHBODY_FILTER = "withbody"


class StackExchangeError(RuntimeError):
    pass


class StackExchangeClient:
    def __init__(self, *, request_delay: float = 0.5, timeout: float = 20.0):
        self.key = os.environ.get("STACKEXCHANGE_KEY")  # optional
        self.request_delay = request_delay
        self.timeout = timeout
        self._last_request = 0.0

    def _throttle(self) -> None:
        wait = self.request_delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def search(
        self,
        site: str,
        query: str,
        *,
        sort: str = "creation",
        pagesize: int = 20,
        page: int = 1,
    ) -> dict[str, Any]:
        """Full-text search of questions on one site (``search/advanced``)."""
        params = {
            "site": site,
            "q": query,
            "order": "desc",
            "sort": sort,
            "pagesize": max(1, min(pagesize, 100)),
            "page": page,
            "filter": WITHBODY_FILTER,
        }
        if self.key:
            params["key"] = self.key
        url = f"{BASE}/search/advanced?{urllib.parse.urlencode(params)}"
        headers = {"Accept-Encoding": "gzip", "User-Agent": "thread-finder/0.1"}

        self._throttle()
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                payload = json.loads(raw.decode())
        except urllib.error.HTTPError as exc:  # pragma: no cover - network
            raise StackExchangeError(
                f"Stack Exchange request failed ({exc.code}): {url}"
            ) from exc
        except urllib.error.URLError as exc:  # pragma: no cover - network
            raise StackExchangeError(f"Network error contacting Stack Exchange: {exc}") from exc

        if payload.get("error_message"):
            raise StackExchangeError(payload["error_message"])
        # Respect throttling hints from the API.
        if payload.get("backoff"):
            time.sleep(min(float(payload["backoff"]), 30))
        return payload
