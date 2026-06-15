"""Mode registry. Each ModeSpec declares everything the generic engine needs to
run a mode: its prompt template, JSON schema, display fields, what to persist,
and whether it needs conversation history or is driven by saved mistakes.

Adding a mode = add a spec here + a prompt template + a schema file. No engine
changes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from .structured import Field


@dataclass(frozen=True)
class MistakeMap:
    """How to turn a mode's output into a saved mistake row. `corrected` is the
    field holding the corrected text; a mistake is saved only if it differs from
    the learner's input."""
    corrected: str
    natural: Optional[str] = None
    explanation: Optional[str] = None
    mistake_type_field: Optional[str] = None
    mistake_type_const: str = "other"
    flag_field: Optional[str] = None  # only save when this output field is truthy (e.g. "had_mistake")


@dataclass(frozen=True)
class ModeSpec:
    """Full declarative description of one mode — its prompt template, schema,
    display/required/speech fields, persistence rules, and mode-aware safety
    knobs — letting the generic engine run it with no mode-specific code."""
    key: str
    template: str                 # prompt template name (content/prompts/<template>.txt)
    schema_name: str              # JSON schema name (content/prompts/schemas/<schema_name>.json)
    display_fields: List[Field]   # ordered (json_key, label) shown to the learner
    required: List[str]           # fields that must be present + non-empty
    # Result fields (ordered) to read aloud for TTS — the natural/spoken part, not
    # the labelled card. None = speak every display field's value.
    speech_fields: Optional[List[str]] = None
    needs_history: bool = False
    from_mistakes: bool = False
    mistake_map: Optional[MistakeMap] = None
    max_tokens: int = 512
    grounding: Optional[str] = None   # "vocab" | "daily_q" — inject curated content
    saves_vocab: bool = False         # persist taught words to vocabulary_items
    # Mode-aware safety:
    restricted_categories: Optional[List[str]] = None  # which keyword categories to enforce (None = all)
    borderline_classifier: bool = True                 # run the LLM "is this safe?" check on borderline input
    english_check_fields: Optional[List[str]] = None   # fields the English-only output check applies to (None = all)
    check_input_language: bool = True                  # enforce English on INPUT (off for code: jargon trips detection)


MODES: dict = {
    "grammar": ModeSpec(
        key="grammar",
        template="grammar_correction",
        schema_name="grammar",
        display_fields=[
            ("corrected_sentence", "Corrected sentence"),
            ("more_natural_sentence", "More natural sentence"),
            ("explanation", "Explanation"),
            ("practice_sentence", "Practice"),
        ],
        required=["corrected_sentence", "more_natural_sentence", "explanation",
                  "practice_sentence", "mistake_type"],
        speech_fields=["more_natural_sentence", "explanation"],
        mistake_map=MistakeMap(
            corrected="corrected_sentence",
            natural="more_natural_sentence",
            explanation="explanation",
            mistake_type_field="mistake_type",
        ),
    ),
    # Free Practice (absorbs the former Daily mode): a natural, real-person chat.
    # ONLY a single conversational reply is shown — no Correction / Next-question
    # cards — so it feels like talking with a friend. It does not correct grammar
    # (Grammar mode is for that). Pulls a starter from the daily-question bank when
    # the learner gives no topic.
    "free": ModeSpec(
        key="free",
        template="free_practice",
        schema_name="chat",
        display_fields=[("answer", None)],   # None label -> rendered as plain text, no heading
        required=["answer"],
        speech_fields=["answer"],
        needs_history=True,
        grounding="daily_q",
    ),
    "vocab": ModeSpec(
        key="vocab",
        template="vocabulary_practice",
        schema_name="vocabulary",
        display_fields=[
            ("word_1", "Word 1"), ("definition_1", "Meaning"), ("example_1", "Example"),
            ("word_2", "Word 2"), ("definition_2", "Meaning"), ("example_2", "Example"),
            ("word_3", "Word 3"), ("definition_3", "Meaning"), ("example_3", "Example"),
            ("practice_question", "Practice"),
        ],
        required=["word_1", "definition_1", "example_1", "word_2", "definition_2",
                  "example_2", "word_3", "definition_3", "example_3", "practice_question"],
        max_tokens=768,
        grounding="vocab",
        saves_vocab=True,
    ),
    # Code (learn to code in English): an adaptive coding tutor. If the learner
    # asks about a concept, it teaches with a short runnable example; if they paste
    # code or a bug, it explains/fixes it. Output mixes English prose with a real
    # code snippet, so the English-only output check applies ONLY to the prose
    # fields (code + language are exempt) and TTS skips the code. Tech/web
    # vocabulary is allowed; adult/politics/offensive and code_unsafe
    # (hacking/malware) are enforced (incl. an in-stream + post scan of the code).
    # Input-language + the English-practice borderline classifier stay off (input
    # may contain code/jargon).
    "tech": ModeSpec(
        key="tech",
        template="code_lesson",
        schema_name="code_lesson",
        display_fields=[
            ("explanation", "Explanation"),
            ("code", "Code"),
            ("code_explanation", "How it works"),
            ("next_step", "Try next"),
        ],
        required=["explanation", "code", "code_explanation", "next_step"],
        speech_fields=["explanation", "code_explanation", "next_step"],
        needs_history=True,
        max_tokens=768,
        restricted_categories=["politics", "adult", "offensive", "code_unsafe"],
        borderline_classifier=False,
        check_input_language=False,
        english_check_fields=["explanation", "code_explanation", "next_step"],
    ),
}
