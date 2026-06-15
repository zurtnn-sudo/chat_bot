"""Offline English detection.

Primary: lingua-language-detector (accurate, fully offline, good on short text),
restricted to a small candidate set for short-text accuracy.
Fallback: a Latin-script + English-stopword heuristic if lingua is unavailable.

Either way, very short inputs and number/name-like inputs are treated as English
to avoid false blocks.
"""
from __future__ import annotations

import re

_WORD_RE = re.compile(r"[A-Za-z']+")

# Small, high-frequency English markers for the heuristic fallback.
_EN_STOPWORDS = {
    "the", "a", "an", "is", "are", "am", "was", "were", "be", "been", "i", "you",
    "he", "she", "it", "we", "they", "to", "of", "and", "in", "on", "at", "my",
    "your", "do", "does", "did", "have", "has", "had", "this", "that", "for",
    "with", "what", "how", "when", "where", "why", "can", "will", "would", "go",
    "going", "want", "like", "please", "help", "me", "my", "every", "day",
}

_detector = None
_lingua_lang = None


def _try_load_lingua():
    """Lazily build the lingua detector (restricted to English + common learner L1s)
    once; sets _detector to False as a sentinel if lingua is unavailable."""
    global _detector, _lingua_lang
    if _detector is not None:
        return
    try:
        from lingua import Language, LanguageDetectorBuilder

        _lingua_lang = Language
        # Restrict candidates: English plus a few common learner L1s. This both
        # speeds detection and improves short-text accuracy.
        langs = [
            Language.ENGLISH, Language.SPANISH, Language.FRENCH, Language.GERMAN,
            Language.PORTUGUESE, Language.ARABIC, Language.CHINESE, Language.RUSSIAN,
            Language.HINDI, Language.JAPANESE, Language.KOREAN, Language.TURKISH,
        ]
        _detector = LanguageDetectorBuilder.from_languages(*langs).build()
    except Exception:
        _detector = False  # sentinel: not available


def _looks_trivial(text: str) -> bool:
    """Whitelist very short / non-linguistic inputs as English."""
    stripped = text.strip()
    if len(stripped) <= 3:
        return True
    words = _WORD_RE.findall(stripped)
    # No alphabetic words (numbers, punctuation, emoji) -> don't block on language.
    if not words:
        return True
    if len(words) <= 1 and len(stripped) <= 12:
        return True
    return False


def _heuristic_is_english(text: str) -> bool:
    """Fallback English check when lingua is unavailable: Latin-script + stopword
    signal, erring toward English to avoid false blocks on learner input."""
    words = [w.lower() for w in _WORD_RE.findall(text)]
    if not words:
        return True
    latin_ratio = len(words) / max(1, len(text.split()))
    stop_hits = sum(1 for w in words if w in _EN_STOPWORDS)
    # English if it's Latin-script with at least one common stopword, or short.
    if stop_hits >= 1 and latin_ratio >= 0.5:
        return True
    # Mostly-Latin with several words but no stopwords -> likely another Latin
    # language; treat as non-English only when reasonably long.
    if len(words) >= 4 and stop_hits == 0:
        return False
    return True


def is_english(text: str) -> bool:
    """Return True if `text` is (treated as) English. Trivial inputs pass; otherwise
    use lingua when available, falling back to the heuristic."""
    if _looks_trivial(text):
        return True

    _try_load_lingua()
    if _detector:
        try:
            detected = _detector.detect_language_of(text)
            if detected is None:
                return _heuristic_is_english(text)
            return detected == _lingua_lang.ENGLISH
        except Exception:
            return _heuristic_is_english(text)

    return _heuristic_is_english(text)
