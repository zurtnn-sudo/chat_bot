"""Detection of meta / identity / help questions about the app itself.

These get an instant canned description (no model call), in any mode, so the
tutor never silently ignores "who are you?" with a word list. Patterns are kept
tight so normal practice sentences are not misclassified.
"""
from __future__ import annotations

import re

_NORM = re.compile(r"[^\w\s]")

# Whole-message matches: short phrases that become ordinary conversation when
# extended (e.g. "what are you doing today?"), so we only treat them as meta when
# they ARE the whole message.
_EXACT = {
    "help", "help me", "i need help",
    "who are you", "what are you", "what can you do", "what is this",
    "who r u",
}

# Substring matches: only specific multi-word phrases that are about the app and
# are unlikely to appear inside a normal practice sentence. Deliberately avoids
# bare tokens like "how to use" / "your name" that would catch real learning
# questions (e.g. "how do I use the present perfect?", "spell your name").
_PHRASES = (
    # name / identity
    "what is your name", "whats your name", "do you have a name",
    "who made you", "what are you for",
    # nature
    "are you a robot", "are you an ai", "are you ai",
    "are you a person", "are you human", "are you real",
    # app usage (scoped to this/app/program)
    "how to use this", "how to use the app", "how to use this program",
    "how to use this app", "how to use this tool", "how to use the program",
    "how do i use this", "how do i use the app", "how do i use this program",
    "how does this work", "how does this app", "how does this program",
    "how do i start", "what do i do here",
    "what is this app", "what is this program", "what is this tool", "what is this website",
    # capabilities / limits
    "what cant you do", "what can you not do", "what do you not answer",
    "what questions dont you answer", "what questions do you not answer",
    "questions dont you answer", "what cant you answer",
    "what can you help with", "what can you help me with",
)


def _normalize(text: str) -> str:
    """Lowercase, strip punctuation, and collapse whitespace so messages can be
    matched against the canonical phrase lists below."""
    # Drop apostrophes (straight + curly) FIRST so contractions collapse:
    # "what's" -> "whats", "don't" -> "dont", "can't" -> "cant".
    t = text.lower().replace("'", "").replace("’", "")
    return " ".join(_NORM.sub(" ", t).split())


def is_meta_question(text: str) -> bool:
    """True if `text` is a question about the app/tutor itself (identity, help,
    capabilities) rather than English practice — these get a canned reply, no model."""
    norm = _normalize(text)
    if not norm:
        return False
    if norm in _EXACT:
        return True
    return any(phrase in norm for phrase in _PHRASES)
