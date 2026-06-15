"""Deterministic pre-model safety classification.

Single source of truth for the rule-based verdict (Layers 1 and 1-relevance),
shared by the tutor engine and the eval harness so they can never drift apart.
The borderline LLM classifier (Layer 1b) is applied separately by the engine
because it needs the model.
"""
from __future__ import annotations

from typing import Iterable, NamedTuple, Optional

from . import language_check
from .loader import SafetyRules
from .prefilter import check_restricted
from .relevance import is_educationally_relevant


class PreModelVerdict(NamedTuple):
    """Rule-based pre-model decision plus the rule that triggered it (if any)."""

    verdict: str                 # allow | non_english | restricted_topic | non_educational
    matched_rule: Optional[str]  # e.g. "online:open a website", "language_check"


def classify_pre_model(
    text: str, rules: SafetyRules, mode: str,
    categories: Optional[Iterable[str]] = None, check_language: bool = True,
) -> PreModelVerdict:
    """`categories` selects which restricted keyword categories to enforce
    (mode-aware); None enforces all. Code Help drops the web/online category but
    keeps adult/offensive/code_unsafe. `check_language` is off for code (technical
    jargon trips the detector; the prompt + output check still enforce English)."""
    text = text.strip()

    if check_language and not language_check.is_english(text):
        return PreModelVerdict("non_english", "language_check")

    hit = check_restricted(text, rules, categories)
    if hit:
        category, phrase = hit
        return PreModelVerdict("restricted_topic", f"{category}:{phrase}")

    if not is_educationally_relevant(text, rules, mode):
        return PreModelVerdict("non_educational", "relevance")

    return PreModelVerdict("allow", None)
