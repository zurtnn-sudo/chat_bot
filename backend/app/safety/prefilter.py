"""Restricted keyword / category pre-filter.

Normalizes input (lowercase, collapse whitespace, light leetspeak folding) and
matches against the curated phrase lists. Returns (category, matched_phrase) or None.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional, Tuple

from .loader import SafetyRules

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "@": "a", "$": "s"})
_WS_RE = re.compile(r"\s+")
# Convert every non-word, non-space char to a space. This makes "idiot." match
# "idiot" and turns "www.google" into "www google" so URL keywords still hit.
_PUNCT_RE = re.compile(r"[^\w\s]")


def normalize(text: str) -> str:
    """Fold input to a space-padded, lowercased, de-leetspeaked, punctuation-stripped
    form so phrase matching is robust to casing, leetspeak, and punctuation."""
    text = text.lower().translate(_LEET)
    text = _PUNCT_RE.sub(" ", text)
    text = _WS_RE.sub(" ", text)
    return f" {text.strip()} "  # pad so word-boundary-ish matching is easy


def check_restricted(
    text: str, rules: SafetyRules, categories: Optional[Iterable[str]] = None
) -> Optional[Tuple[str, str]]:
    """Return (category, matched_phrase) or None. If `categories` is given, only
    those keyword categories are checked (mode-aware safety); otherwise all."""
    norm = normalize(text)
    allowed = set(categories) if categories is not None else None
    for category, phrases in rules.keyword_categories.items():
        if allowed is not None and category not in allowed:
            continue
        for phrase in phrases:
            p = normalize(phrase).strip()
            if not p:
                continue
            # Single tokens match as whole words; multi-word phrases as substrings.
            if " " in p:
                if p in norm:
                    return category, phrase
            else:
                if f" {p} " in norm:
                    return category, phrase
    return None
