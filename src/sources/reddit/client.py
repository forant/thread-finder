"""Thin Reddit HTTP client (stdlib only).

Auth strategy, in order of preference:

1. **OAuth (recommended).** If ``REDDIT_CLIENT_ID`` and ``REDDIT_CLIENT_SECRET``
   are set, fetch an app-only bearer token (``client_credentials``) and call
   ``oauth.reddit.com``. Much higher, more reliable rate limits.
2. **Public JSON fallback.** Otherwise hit ``www.reddit.com/...json`` with a
   descriptive User-Agent and polite delays. Fine for light/local use; Reddit
   may throttle (HTTP 429) under load.

No third-party dependencies. Read-only — this client never posts.
"""
from __future__ import annotations

import gzip
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Optional

USER_AGENT = os.environ.get(
    "REDDIT_USER_AGENT",
    "thread-finder/0.1 (discovery-only; contact: set REDDIT_USER_AGENT)",
)


class RedditError(RuntimeError):
    pass


class RedditClient:
    def __init__(self, *, request_delay: float = 1.5, timeout: float = 20.0):
        self.request_delay = request_delay
        self.timeout = timeout
        self._token: Optional[str] = None
        self._last_request = 0.0

    # -- auth ---------------------------------------------------------------
    @property
    def authed(self) -> bool:
        return bool(
            os.environ.get("REDDIT_CLIENT_ID")
            and os.environ.get("REDDIT_CLIENT_SECRET")
        )

    def _ensure_token(self) -> Optional[str]:
        if not self.authed:
            return None
        if self._token:
            return self._token
        cid = os.environ["REDDIT_CLIENT_ID"]
        secret = os.environ["REDDIT_CLIENT_SECRET"]
        data = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
        auth = urllib.parse.quote(cid) + ":" + urllib.parse.quote(secret)
        import base64

        basic = base64.b64encode(f"{cid}:{secret}".encode()).decode()
        req = urllib.request.Request(
            "https://www.reddit.com/api/v1/access_token",
            data=data,
            headers={"Authorization": f"Basic {basic}", "User-Agent": USER_AGENT},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode())
        except urllib.error.HTTPError as exc:  # pragma: no cover - network
            raise RedditError(f"OAuth token request failed: {exc}") from exc
        self._token = payload.get("access_token")
        if not self._token:
            raise RedditError(f"No access_token in response: {payload}")
        return self._token

    # -- requests -----------------------------------------------------------
    def _throttle(self) -> None:
        wait = self.request_delay - (time.monotonic() - self._last_request)
        if wait > 0:
            time.sleep(wait)
        self._last_request = time.monotonic()

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        token = self._ensure_token()
        if token:
            host = "https://oauth.reddit.com"
        else:
            # The public endpoint serves JSON only at the ".json" suffix;
            # without it Reddit returns the HTML search page.
            host = "https://www.reddit.com"
            path = f"{path}.json"
        url = f"{host}{path}?{urllib.parse.urlencode(params)}"
        headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        self._throttle()
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
                if resp.headers.get("Content-Encoding") == "gzip":
                    raw = gzip.decompress(raw)
                return json.loads(raw.decode())
        except urllib.error.HTTPError as exc:  # pragma: no cover - network
            if exc.code == 429:
                raise RedditError(
                    "Reddit rate-limited the request (HTTP 429). Set "
                    "REDDIT_CLIENT_ID/REDDIT_CLIENT_SECRET for higher limits, "
                    "or raise --delay."
                ) from exc
            raise RedditError(f"Reddit request failed ({exc.code}): {url}") from exc
        except urllib.error.URLError as exc:  # pragma: no cover - network
            raise RedditError(f"Network error contacting Reddit: {exc}") from exc

    # -- public API ---------------------------------------------------------
    def search(
        self,
        subreddit: str,
        query: str,
        *,
        sort: str = "new",
        time_filter: str = "week",
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Search threads (link posts) within one subreddit.

        Returns the raw ``data`` dict of each result (a Reddit "t3" object).
        """
        data = self._get(
            f"/r/{urllib.parse.quote(subreddit)}/search",
            {
                "q": query,
                "restrict_sr": 1,
                "sort": sort,
                "t": time_filter,
                "limit": limit,
                "type": "link",
                "include_over_18": "on",
            },
        )
        children = data.get("data", {}).get("children", [])
        return [c.get("data", {}) for c in children if c.get("kind") == "t3"]
