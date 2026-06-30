"""Cycling intent classification + suggested comment angles.

Keyword-driven, deterministic, and easy to audit. Each intent has a list of
phrase signals. ``classify`` counts hits per intent and picks the strongest;
ties break toward the more *specific* intent via PRIORITY order.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ...core.scoring import IntentMatch

if TYPE_CHECKING:  # avoid runtime import cycle
    from ...core.models import Thread

# Seed intent categories (most specific first — used for tie-breaking).
INTENT_CATEGORIES: list[str] = [
    "trainerroad_vs_zwift",
    "trainerroad_alternative",
    "improve_wkg",
    "wkg",
    "ftp_benchmarks",
    "ftp",
    "cycling_zones",
    "adaptive_training",
    "recovery",
    "interval_training",
    "endurance_training",
    "smart_trainer",
    "generic_training",  # fallback, no keywords
]

KEYWORDS: dict[str, list[str]] = {
    "trainerroad_vs_zwift": [
        "trainerroad vs zwift", "zwift vs trainerroad", "tr vs zwift",
        "zwift or trainerroad", "trainerroad or zwift", "tr or zwift",
    ],
    "trainerroad_alternative": [
        "trainerroad alternative", "alternative to trainerroad",
        "instead of trainerroad", "cheaper than trainerroad", "quit trainerroad",
        "leaving trainerroad", "cancel trainerroad", "tr alternative",
        "replace trainerroad", "ditch trainerroad",
    ],
    "improve_wkg": [
        "improve w/kg", "increase w/kg", "raise w/kg", "boost w/kg",
        "better power to weight", "improve power to weight", "climbing power",
        "get faster uphill", "improve power-to-weight",
    ],
    "wkg": [
        "w/kg", "wkg", "watts per kilo", "watts per kilogram", "power to weight",
        "power-to-weight", "watt/kg", "w per kg",
    ],
    "ftp_benchmarks": [
        "is my ftp good", "good ftp", "average ftp", "ftp for my age",
        "decent ftp", "ftp percentile", "ftp normal", "respectable ftp",
        "ftp compare",
    ],
    "ftp": [
        "ftp test", "functional threshold", "20 minute test", "20-minute test",
        "ramp test", "estimate ftp", "calculate ftp", "what's my ftp",
        "whats my ftp", "raise my ftp", "ftp number", "ftp", "set my ftp",
    ],
    "cycling_zones": [
        "zone 2", "zone two", "z2", "power zones", "heart rate zones",
        "training zones", "sweet spot", "tempo zone", "threshold zone",
        "endurance zone", "zone calculator",
    ],
    "adaptive_training": [
        "adaptive training", "adaptive workouts", "ai training plan",
        "personalized training plan", "personalised training plan",
        "adaptive cycling", "auto adjust workout", "plan that adapts",
        "dynamic training plan", "too rigid", "rigid plan", "flexible plan",
    ],
    "recovery": [
        "recovery ride", "recovery day", "rest day", "overtrained",
        "overtraining", "feeling fatigued", "need rest", "recovery week",
        "easy day", "burnt out", "burned out",
    ],
    "interval_training": [
        "intervals", "vo2 max", "vo2max", "interval workout", "anaerobic",
        "sprint intervals", "over-unders", "over unders", "threshold intervals",
    ],
    "endurance_training": [
        "endurance ride", "base training", "long ride", "aerobic base",
        "base miles", "building endurance", "long slow distance", "lsd ride",
    ],
    "smart_trainer": [
        "smart trainer", "wahoo kickr", "kickr", "tacx", "erg mode",
        "indoor trainer", "direct drive trainer", "saris", "elite trainer",
        "indoor cycling app", "trainer workout", "smart trainer workout",
    ],
}

_PRIORITY = {intent: i for i, intent in enumerate(INTENT_CATEGORIES)}


def _count_hits(text: str, phrases: list[str]) -> list[str]:
    hits: list[str] = []
    for phrase in phrases:
        # word-ish boundary so "ftp" doesn't match "sftp"; phrases with
        # punctuation (w/kg, over-unders) fall back to substring.
        if re.search(r"[^\w/+-]", phrase) or "/" in phrase:
            if phrase in text:
                hits.append(phrase)
        elif re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text):
            hits.append(phrase)
    return hits


def classify(thread: "Thread") -> IntentMatch:
    text = thread.text().lower()
    best_intent = "generic_training"
    best_hits: list[str] = []
    best_key = (-1, 0)  # (hit_count, -priority_index) maximize

    for intent, phrases in KEYWORDS.items():
        hits = _count_hits(text, phrases)
        if not hits:
            continue
        key = (len(hits), -_PRIORITY[intent])
        if key > best_key:
            best_key = key
            best_intent = intent
            best_hits = hits

    confidence = min(1.0, len(best_hits) / 2.0) if best_hits else 0.0
    return IntentMatch(intent=best_intent, matched_keywords=best_hits, confidence=confidence)


# Suggested angles keep us in "be genuinely helpful" mode — never a sales pitch.
_ANGLES: dict[str, str] = {
    "ftp": "Walk through how to estimate FTP (ramp vs 20-min × 0.95) and what number to actually train with.",
    "ftp_benchmarks": "Give honest context on whether their FTP is 'good' for their level — emphasize trajectory over the absolute number.",
    "cycling_zones": "Explain how to derive zones from FTP and what each zone is for; clarify the Zone 2 confusion.",
    "wkg": "Show how W/kg is computed and why it matters more than raw watts for climbing/racing.",
    "improve_wkg": "Share the two levers (watts up, weight sensible) and a realistic timeline; warn against crash dieting.",
    "trainerroad_alternative": "Acknowledge what they liked/disliked about TR, then compare a couple of genuine alternatives on the specific gap they named.",
    "trainerroad_vs_zwift": "Lay out the real trade-off: structured-progression vs gamified-motivation, and which fits their goal.",
    "adaptive_training": "Explain what 'adaptive' actually means day-to-day and where rigid plans break down for time-crunched riders.",
    "smart_trainer": "Help with the concrete trainer/app question; mention ERG vs resistance and app options if relevant.",
    "interval_training": "Give a concrete interval prescription for their goal; keep it actionable.",
    "endurance_training": "Reinforce base/Zone 2 fundamentals and how to structure long rides.",
    "recovery": "Validate that recovery is training; suggest signs to watch and how to adjust load.",
    "generic_training": "Answer the specific question plainly and helpfully.",
}


def comment_angle(intent: str, thread: "Thread") -> str:
    return _ANGLES.get(intent, _ANGLES["generic_training"])
