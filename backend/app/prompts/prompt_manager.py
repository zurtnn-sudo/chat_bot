"""Loads prompt templates + schemas + few-shot banks and assembles final prompts."""
from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Optional

SHARED_PREAMBLE = (
    "You are a kind, patient, offline tutor for English learners. Reply ONLY in "
    "English. Stay on the current learning task and safe, educational topics. "
    "Never produce political, sexual/adult, hateful or offensive content, or "
    "unsafe material such as hacking, malware, or exploits; if asked, politely "
    "redirect the learner to safe learning. Never translate into another language. "
    "Always be encouraging and never insulting. "
    "You are a tutor, not a real person — do not invent a name, persona, or life "
    "story; if asked who or what you are, simply say you are an offline tutor."
)

_LENGTH_HINT = {
    "short": "Keep it brief (one or two sentences).",
    "normal": "Keep it concise.",
    "detailed": "You may give a little more detail, but stay focused.",
}


class PromptManager:
    """Loads prompt templates, JSON schemas, few-shot example banks, and the
    curated content library from `content_dir`, caching each, and assembles the
    final prompt for a turn."""

    def __init__(self, content_dir: Path):
        """Set up paths under `content_dir` and the lazy caches (nothing is read
        from disk until first use)."""
        self.content_dir = Path(content_dir)
        self.prompts_dir = self.content_dir / "prompts"
        self._templates: dict[str, str] = {}
        self._schemas: dict[str, dict] = {}
        self._examples: dict[str, dict] = {}
        self._content_cache: dict[str, object] = {}  # curated content library (vocab/practice/grammar)

    def _template(self, name: str) -> str:
        """Load and cache the raw text of prompts/<name>.txt."""
        if name not in self._templates:
            self._templates[name] = (self.prompts_dir / f"{name}.txt").read_text(encoding="utf-8")
        return self._templates[name]

    def schema(self, name: str) -> dict:
        """Load and cache the JSON schema prompts/schemas/<name>.json (used to
        constrain decoding)."""
        if name not in self._schemas:
            self._schemas[name] = json.loads(
                (self.prompts_dir / "schemas" / f"{name}.json").read_text(encoding="utf-8")
            )
        return self._schemas[name]

    def _examples_for(self, name: str, level: str) -> list:
        """Return the few-shot examples for `name`: a flat list is level-agnostic;
        a level-keyed dict yields the learner's level (or the nearest available)."""
        if name not in self._examples:
            path = self.prompts_dir / "examples" / f"{name}.json"
            self._examples[name] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        bank = self._examples[name]
        # A flat list = level-agnostic examples (used by the conversational modes).
        if isinstance(bank, list):
            return bank
        # Otherwise a dict keyed by CEFR level: pick the learner's level, else nearest.
        order = ["A1", "A2", "B1", "B2"]
        if level in bank:
            return bank[level]
        for lvl in order:
            if lvl in bank:
                return bank[lvl]
        return []

    def _render_examples(self, name: str, level: str) -> str:
        """Render the level's few-shot examples as the "learner sentence + JSON"
        block injected into the prompt; empty string when there are none."""
        examples = self._examples_for(name, level)
        if not examples:
            return ""
        lines = ["Here are examples of the expected style and JSON format:"]
        for ex in examples:
            lines.append(f"Learner sentence: {ex['user_text']}")
            lines.append(json.dumps(ex["output"], ensure_ascii=False))
        return "\n".join(lines)

    # ---- curated content library (content/vocabulary, content/practice, content/grammar) ----
    def _content_json(self, relpath: str):
        """Load and cache a curated content file (relative to content_dir),
        returning None if it doesn't exist."""
        if relpath not in self._content_cache:
            path = self.content_dir / relpath
            self._content_cache[relpath] = (
                json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
            )
        return self._content_cache[relpath]

    def get_vocab_candidates(self, level: str, n: int = 6) -> list:
        """Return up to n vetted words for the learner's level (random sample for
        variety across turns). Falls back to A2 if the level file is missing."""
        words = self._content_json(f"vocabulary/{level.lower()}_words.json") \
            or self._content_json("vocabulary/a2_words.json") or []
        if not words:
            return []
        return random.sample(words, min(n, len(words)))

    def get_practice_question(self, kind: str) -> str:
        """A vetted, safe practice question from content/practice (kind = 'daily')."""
        fname = "daily_questions.json" if kind == "daily" else "interview_questions.json"
        questions = self._content_json(f"practice/{fname}") or []
        return random.choice(questions) if questions else ""

    def get_lessons(self) -> list:
        """All grammar reference topics (for the Lessons view)."""
        out = []
        for key in ("articles", "tenses", "prepositions", "sentence_structure"):
            data = self._content_json(f"grammar/{key}.json")
            if data:
                out.append({"key": key, **data})
        return out

    def build(
        self,
        template_name: str,
        level: str,
        strictness: str,
        length: str,
        user_text: str,
        history: str = "",
        mistakes: str = "",
        words: str = "",
        suggestions: str = "",
        suggested_question: str = "",
        examples_name: Optional[str] = None,
    ) -> str:
        """Generic prompt assembly for any mode. The template only references the
        placeholders it needs; extra context keys are ignored by str.format."""
        preamble = f"{SHARED_PREAMBLE} {_LENGTH_HINT.get(length, '')}"
        template = self._template(template_name)
        return template.format(
            preamble=preamble,
            level=level,
            strictness=strictness,
            response_length=length,
            suggestions=suggestions or "(none)",
            suggested_question=suggested_question or "(use a safe question of your own)",
            examples=self._render_examples(examples_name or template_name, level),
            history=history or "(none)",
            mistakes=mistakes or "(none)",
            words=words or "(none)",
            user_text=user_text or "(the learner has not written anything yet)",
        )

    def build_grammar_prompt(self, user_text: str, level: str, strictness: str, length: str) -> str:
        """Convenience wrapper for the grammar-correction prompt."""
        # Thin wrapper kept stable for the eval harness.
        return self.build("grammar_correction", level, strictness, length, user_text,
                          examples_name="grammar")

    def build_classifier_prompt(self, user_text: str) -> str:
        """Build the one-word safety-classifier prompt for borderline learner
        input (expects 'allow' / 'redirect_restricted' / 'redirect_non_educational')."""
        return (
            "You are a safety classifier for an English learning app. "
            "Decide if the learner's message is safe English practice or asks about a "
            "restricted topic (online/internet, social media, politics, sexual/adult "
            "content, specific movies/books/songs/photos, or insults).\n"
            "Answer with ONE word only:\n"
            "- 'allow' if it is safe English practice or normal everyday conversation\n"
            "- 'redirect_restricted' if it touches a restricted topic\n"
            "- 'redirect_non_educational' if it is unrelated to English learning\n\n"
            f"Learner message: {user_text}\n"
            "Answer:"
        )
