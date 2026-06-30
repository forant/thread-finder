"""Generic scoring + analysis pipeline.

This module is project-agnostic. All topical knowledge (which keywords mean
which topic, how much each signal is worth) is injected via the
:class:`~src.core.project.Project` instance. Core only knows *how* to combine
signals into a relevance score, not *what* the signals mean.

The tool only *surfaces* topically-relevant threads to read and reply to. It
does not map threads to pages, suggest links, or do anything promotional.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .models import Opportunity, Thread, make_opportunity
from .project import Project


@dataclass
class IntentMatch:
    """Result of project intent classification for one thread."""

    intent: str
    matched_keywords: list[str] = field(default_factory=list)
    confidence: float = 0.0


_QUESTION_WORDS = (
    "how", "what", "which", "why", "should", "is it", "are there", "can i",
    "anyone", "recommend", "advice", "help", "looking for", "suggestions",
    "best way", "where do", "do i need", "worth it",
)


def looks_like_question(thread: Thread) -> bool:
    """Generic (non-topical) check that a thread is actually *asking* something."""
    text = thread.text().lower()
    if "?" in text:
        return True
    head = text[:160]
    return any(w in head for w in _QUESTION_WORDS)


def _band(score: float) -> int:
    """Map a raw opportunity score onto a 1-5 relevance band."""
    if score >= 6:
        return 5
    if score >= 4:
        return 4
    if score >= 2:
        return 3
    if score >= 0.5:
        return 2
    return 1


def analyze(thread: Thread, project: Project) -> Opportunity:
    """Turn a normalized :class:`Thread` into a scored :class:`Opportunity`."""
    opp = make_opportunity(thread, project.id)

    rules = project.scoring_rules
    weights: dict[str, float] = rules.WEIGHTS
    thresholds: dict[str, Any] = rules.THRESHOLDS

    # 1) Topical intent (project-supplied) — what is this thread about?
    match: IntentMatch = project.intent_rules.classify(thread)
    opp.intent = match.intent

    # 2) Signals.
    on_topic = match.intent != "generic_training"      # relevant to my interests
    is_question = looks_like_question(thread)
    specific_question = on_topic and is_question
    recent = thread.age_hours < thresholds["fresh_hours"]
    crowded = thread.num_comments >= thresholds["crowded_comments"]
    uncrowded = thread.num_comments < thresholds["sweet_spot_comments"]
    is_noise = _is_noise(thread, rules) and not is_question

    # 3) Build the score transparently.
    breakdown: list[dict[str, Any]] = []

    def add(label: str, applies: bool, key: str) -> None:
        if applies and weights.get(key):
            breakdown.append({"label": label, "delta": weights[key]})

    add("specific question to answer", specific_question, "specific_question")
    add("on-topic (relevant to my interests)", on_topic, "on_topic")
    add("recent thread", recent, "recent")
    add("not crowded yet", uncrowded, "uncrowded")
    add("noise (memes / gear flex / chatter)", is_noise, "noise_penalty")
    add("already crowded", crowded, "crowded_penalty")

    score = round(sum(b["delta"] for b in breakdown), 2)
    opp.score = score
    opp.score_breakdown = breakdown
    opp.relevance_score = _band(score)

    # 4) Recommended action + human reason (read/reply triage; no links).
    opp.recommended_action, opp.reason = _decide_action(
        is_noise=is_noise,
        on_topic=on_topic,
        specific_question=specific_question,
    )

    # 5) Risk notes.
    risks: list[str] = []
    if crowded:
        risks.append(f"Crowded ({thread.num_comments} comments) — likely already answered.")
    note = project.community_rules(thread.source, thread.source_context).get("note")
    if note:
        risks.append(note)
    opp.risk_notes = " ".join(risks)

    # 6) Suggested reply angle (project-supplied phrasing) — how you might help.
    opp.comment_angle = project.intent_rules.comment_angle(match.intent, thread)

    return opp


def _is_noise(thread: Thread, rules: Any) -> bool:
    text = thread.text().lower()
    for kw in getattr(rules, "NOISE_KEYWORDS", []):
        if re.search(rf"\b{re.escape(kw)}\b", text):
            return True
    return False


def _decide_action(
    *,
    is_noise: bool,
    on_topic: bool,
    specific_question: bool,
) -> tuple[str, str]:
    if is_noise:
        return "skip", "Looks like memes / gear flexing / generic chatter — low value."
    if specific_question:
        return (
            "worth_replying",
            "A specific on-topic question you could answer helpfully.",
        )
    if on_topic:
        return (
            "read_for_context",
            "On-topic and worth reading, but not a direct question to answer.",
        )
    return "skip", "Not clearly relevant to your topics right now."
