"""Loads the safety rule files from content/safety into memory once at startup."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class SafetyRules:
    """In-memory bundle of the safety rule files (templates, keywords, topics)."""

    refusal_templates: dict = field(default_factory=dict)
    keyword_categories: dict = field(default_factory=dict)  # category -> [phrases]
    topic_categories: list = field(default_factory=list)
    safe_topics: list = field(default_factory=list)

    def template(self, reason: str) -> str:
        """Return the refusal message for `reason`, falling back to a generic one."""
        return self.refusal_templates.get(
            reason, self.refusal_templates.get("non_educational", "Let's practice English.")
        )


def _load_json(path: Path) -> dict:
    """Read and parse a UTF-8 JSON file."""
    return json.loads(path.read_text(encoding="utf-8"))


def load_safety_rules(content_dir: Path) -> SafetyRules:
    """Load all safety rule files under content_dir/safety into a SafetyRules."""
    safety_dir = Path(content_dir) / "safety"
    return SafetyRules(
        refusal_templates=_load_json(safety_dir / "refusal_templates.json"),
        keyword_categories=_load_json(safety_dir / "restricted_keywords.json").get("categories", {}),
        topic_categories=_load_json(safety_dir / "restricted_topics.json").get("categories", []),
        safe_topics=_load_json(safety_dir / "safe_topics.json").get("topics", []),
    )
