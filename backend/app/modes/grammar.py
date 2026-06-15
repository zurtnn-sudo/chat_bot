"""Grammar Correction mode (MVP).

Builds the constrained prompt, parses the JSON the model returns, renders the
4-section display text, and describes what to persist (the mistake).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Optional

# Display order + labels for the 4 learner-facing sections. `mistake_type` is
# metadata (not shown). Constrained decoding (GBNF from the JSON schema) emits
# properties in schema order, so these complete left-to-right during streaming.
DISPLAY_FIELDS = [
    ("corrected_sentence", "Corrected sentence"),
    ("more_natural_sentence", "More natural sentence"),
    ("explanation", "Explanation"),
    ("practice_sentence", "Practice"),
]

# Matches a COMPLETE JSON string value for a given key: "key": "....."
_COMPLETE = {k: re.compile(r'"' + k + r'"\s*:\s*"((?:[^"\\]|\\.)*)"') for k, _ in DISPLAY_FIELDS}
# Matches the OPENING of a value: "key": "   (the partial, still-streaming one)
_OPENING = {k: re.compile(r'"' + k + r'"\s*:\s*"') for k, _ in DISPLAY_FIELDS}


def _unescape_partial(s: str) -> str:
    """Best-effort unescape of an in-progress JSON string fragment (no closing
    quote yet). Drops a dangling backslash so we never render half an escape."""
    if s.endswith("\\"):
        s = s[:-1]
    return (
        s.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")
    )


def render_partial_display(buf: str) -> str:
    """Render whatever of the 4 sections is available from a partial JSON buffer.

    Completed fields show fully; the one currently streaming shows its partial
    text with an ellipsis. Never exposes raw JSON braces to the learner.
    """
    lines = []
    for key, label in DISPLAY_FIELDS:
        m = _COMPLETE[key].search(buf)
        if m:
            value = json.loads('"' + m.group(1) + '"')
            lines.append(f"{label}:\n{value}")
            continue
        # Not complete yet — is it the one currently streaming?
        om = _OPENING[key].search(buf)
        if om:
            partial = _unescape_partial(buf[om.end():])
            lines.append(f"{label}:\n{partial}…")
        break  # fields are ordered; nothing after this is available yet
    return "\n\n".join(lines)


@dataclass
class GrammarOutput:
    """Parsed, validated grammar-correction result: the four learner-facing
    sections plus the (hidden) mistake_type metadata."""
    corrected_sentence: str
    more_natural_sentence: str
    explanation: str
    practice_sentence: str
    mistake_type: str

    @classmethod
    def parse(cls, raw: str) -> Optional["GrammarOutput"]:
        """Build a GrammarOutput from the model's raw JSON, or None if it can't be
        parsed or a required field is missing."""
        data = _extract_json(raw)
        if data is None:
            return None
        try:
            return cls(
                corrected_sentence=str(data["corrected_sentence"]).strip(),
                more_natural_sentence=str(data["more_natural_sentence"]).strip(),
                explanation=str(data["explanation"]).strip(),
                practice_sentence=str(data["practice_sentence"]).strip(),
                mistake_type=str(data.get("mistake_type", "other")).strip() or "other",
            )
        except (KeyError, TypeError):
            return None

    def as_dict(self) -> dict:
        """Return the result as a plain dict (e.g. for the API `result` field)."""
        return {
            "corrected_sentence": self.corrected_sentence,
            "more_natural_sentence": self.more_natural_sentence,
            "explanation": self.explanation,
            "practice_sentence": self.practice_sentence,
            "mistake_type": self.mistake_type,
        }

    def render_display(self, original: str) -> str:
        """Render the final 4-section display text the learner sees."""
        return (
            f"Corrected sentence:\n{self.corrected_sentence}\n\n"
            f"More natural sentence:\n{self.more_natural_sentence}\n\n"
            f"Explanation:\n{self.explanation}\n\n"
            f"Practice:\n{self.practice_sentence}"
        )

    def is_mistake(self, original: str) -> bool:
        """True if the correction differs from the learner's input (i.e. there was
        an actual mistake worth saving)."""
        return self.corrected_sentence.strip().lower() != original.strip().lower()


def _extract_json(raw: str) -> Optional[dict]:
    """Constrained decoding should give clean JSON, but be defensive."""
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return None
    return None
