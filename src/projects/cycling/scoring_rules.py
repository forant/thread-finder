"""Cycling scoring weights + noise policy.

Pure data consumed by the generic algorithm in ``src.core.scoring``. Tuning the
project's behavior happens here, not in core. The tool only surfaces relevant
threads to read/reply to — there is no page-mapping or link logic.
"""
from __future__ import annotations

# Signal weights. Positives reward relevant, answerable, fresh threads;
# negatives push down noise and already-crowded threads.
WEIGHTS: dict[str, float] = {
    "specific_question": 2.5,   # a specific on-topic question you could answer
    "on_topic": 1.5,            # relevant to the topics you follow
    "recent": 1.0,              # posted recently
    "uncrowded": 1.0,           # not yet crowded (room to contribute)
    "noise_penalty": -3.0,      # memes / gear flexing / generic chatter
    "crowded_penalty": -2.0,    # already crowded, likely answered
}

THRESHOLDS: dict[str, float] = {
    "fresh_hours": 48,          # "recent" if younger than this
    "crowded_comments": 30,     # "crowded" at/above this many comments
    "sweet_spot_comments": 12,  # "uncrowded" below this many comments
}

# Substrings that flag low-value threads (gear flexing, memes, chatter).
NOISE_KEYWORDS: list[str] = [
    "meme", "n+1", "new bike day", "nbd", "rate my", "bike check",
    "tan lines", "strava art", "cafe stop", "unboxing", "stolen",
    "sock game", "kit of the day", "wattage cottage", "circlejerk",
    "just bought", "first century", "got a flat",
]
