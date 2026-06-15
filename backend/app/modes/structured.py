"""Shared helpers for structured (JSON) mode output.

One implementation of incremental streaming-JSON parsing + display rendering,
parameterized by an ordered list of (json_key, display_label) fields. Used by
every structured mode so the streaming + render behavior is identical and the
4-section format never leaks raw JSON.

Constrained decoding (GBNF from the JSON schema) emits properties in schema
order, so fields complete left-to-right during streaming.
"""
from __future__ import annotations

import json
import re
from typing import List, Optional, Tuple

Field = Tuple[str, Optional[str]]  # (json_key, display_label); label None = render value only

_regex_cache: dict = {}


def _regexes(field_keys: tuple):
    """Return (and cache) per-key (complete-value, opening) regex pairs used to
    pull each field out of a partial JSON buffer during streaming."""
    if field_keys not in _regex_cache:
        _regex_cache[field_keys] = {
            k: (
                re.compile(r'"' + re.escape(k) + r'"\s*:\s*"((?:[^"\\]|\\.)*)"'),
                re.compile(r'"' + re.escape(k) + r'"\s*:\s*"'),
            )
            for k in field_keys
        }
    return _regex_cache[field_keys]


def _unescape_partial(s: str) -> str:
    """Best-effort unescape of an in-progress JSON string fragment (no closing
    quote yet). Drops a dangling backslash so we never render half an escape."""
    if s.endswith("\\"):
        s = s[:-1]
    return s.replace('\\"', '"').replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")


def render_partial(buf: str, fields: List[Field]) -> str:
    """Render whatever of the ordered fields is available from a partial JSON
    buffer. Completed fields render fully; the field currently streaming renders
    its partial text with an ellipsis. Never exposes raw JSON braces."""
    keys = tuple(k for k, _ in fields)
    rx = _regexes(keys)
    lines = []
    for key, label in fields:
        prefix = f"{label}:\n" if label else ""
        comp_full, comp_open = rx[key]
        m = comp_full.search(buf)
        if m:
            value = json.loads('"' + m.group(1) + '"')
            lines.append(f"{prefix}{value}")
            continue
        om = comp_open.search(buf)
        if om:
            lines.append(f"{prefix}{_unescape_partial(buf[om.end():])}…")
        break  # ordered: nothing after the first incomplete field is ready yet
    return "\n\n".join(lines)


def render_final(values: dict, fields: List[Field]) -> str:
    """Render the final, validated values into the labeled section format.
    A falsy label renders the value alone (used for natural, chat-style replies)."""
    parts = []
    for key, label in fields:
        value = values.get(key, "")
        parts.append(f"{label}:\n{value}" if label else f"{value}")
    return "\n\n".join(parts)


def parse_json(raw: str) -> Optional[dict]:
    """Tolerant parse of the model's (constrained) JSON output."""
    raw = raw.strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(raw[start:end + 1])
        except json.JSONDecodeError:
            return None
    return None
