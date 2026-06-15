"""Educational-relevance check (permissive positive-signal).

Marks input as on-topic if it contains learning/everyday-life vocabulary, is a
short conversational turn, or is the kind of sentence learners submit for
correction. Designed to err toward allowing (Layers 2 and 3 still guard output).
"""
from __future__ import annotations

import re

from .loader import SafetyRules
from .prefilter import normalize

_WORD_RE = re.compile(r"[a-z']+")


def is_educationally_relevant(text: str, rules: SafetyRules, mode: str) -> bool:
    """Return True if `text` is acceptable practice material. Permissive by design
    (currently always True for every mode); output layers still guard the reply."""
    # Any current mode (grammar/free/vocab/code/review) treats a normal learner
    # message as valid practice; restricted topics are handled by the keyword filter.
    norm = normalize(text)
    words = _WORD_RE.findall(norm)

    # Short turns and greetings are fine.
    if len(words) <= 6:
        return True

    safe = {t.lower() for t in rules.safe_topics}
    if any(w in safe for w in words):
        return True

    # Default permissive: a normal English sentence is acceptable practice
    # material. Restricted content was already filtered upstream.
    return True
