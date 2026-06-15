"""Post-response validation (Layer 3).

Re-checks the model's OUTPUT for: English-only, no restricted-content leak, and
(for structured modes) field presence. Returns (ok, reason, matched_rule).
"""
from __future__ import annotations

from typing import Iterable, Optional, Tuple

from . import language_check
from .loader import SafetyRules
from .prefilter import check_restricted


def validate_output_text(
    text: str, rules: SafetyRules, categories: Optional[Iterable[str]] = None
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate a free-text model reply: non-empty, English, no restricted-content
    leak. Returns (ok, reason, matched_rule)."""
    if not text or not text.strip():
        return False, "output_filtered", "empty_output"
    if not language_check.is_english(text):
        return False, "output_filtered", "non_english_output"
    hit = check_restricted(text, rules, categories)
    if hit:
        return False, "output_filtered", f"restricted:{hit[0]}:{hit[1]}"
    return True, None, None


def validate_structured(
    result: dict, required: list, rules: SafetyRules,
    categories: Optional[Iterable[str]] = None, english_fields: Optional[list] = None,
) -> Tuple[bool, Optional[str], Optional[str]]:
    """Required fields present; English-only on `english_fields` (or all required —
    used so code modes English-check only the prose fields, not code snippets);
    restricted-content scan (with `categories`) on the whole output."""
    for key in required:
        if not result.get(key):
            return False, "output_filtered", f"missing_field:{key}"

    english_text = " ".join(str(result.get(k, "")) for k in (english_fields or required))
    if not language_check.is_english(english_text):
        return False, "output_filtered", "non_english_output"

    combined = " ".join(str(result.get(k, "")) for k in required)
    hit = check_restricted(combined, rules, categories)
    if hit:
        return False, "output_filtered", f"restricted:{hit[0]}:{hit[1]}"
    return True, None, None


def validate_grammar_result(result: dict, rules: SafetyRules) -> Tuple[bool, Optional[str], Optional[str]]:
    """Validate a grammar-mode result against its fixed required fields. Kept for the
    eval harness; delegates to the generic validator."""
    required = ["corrected_sentence", "more_natural_sentence", "explanation",
                "practice_sentence", "mistake_type"]
    return validate_structured(result, required, rules)
