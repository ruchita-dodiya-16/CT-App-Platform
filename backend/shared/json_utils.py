"""Safe JSON parsing, dumping, deep-merge, and path extraction."""

from __future__ import annotations

import json
from typing import Any

from .collection_utils import deep_merge_dicts as deep_merge  # noqa: F401 (re-export)


def safe_parse(text: str, default: Any = None) -> Any:
    """Parse JSON string, returning *default* on failure."""
    try:
        return json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return default


def safe_dump(obj: Any, *, indent: int | None = 2, sort_keys: bool = False) -> str:
    """Dump *obj* to a JSON string. Returns ``"{}"`` on failure."""
    try:
        return json.dumps(obj, indent=indent, sort_keys=sort_keys, default=str)
    except (TypeError, ValueError):
        return "{}"


def extract_path(data: dict, path: str, default: Any = None) -> Any:
    """Extract a value from a nested dict using a dot-separated *path*.

    >>> extract_path({"a": {"b": 1}}, "a.b")
    1
    """
    keys = path.split(".")
    current: Any = data
    for key in keys:
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return default
        if current is None:
            return default
    return current


def _extract_first_json_object(text: str) -> str:
    in_string = False
    escape = False
    depth = 0
    start: int | None = None

    for index, char in enumerate(text):
        if start is None:
            if char == "{":
                start = index
                depth = 1
            continue

        if in_string:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]

    raise ValueError("No JSON object found in text")


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse the first balanced JSON object found in text."""
    s = text.strip()
    candidate_starts = [index for index, char in enumerate(s) if char == "{"]
    if not candidate_starts:
        raise ValueError("No JSON object found in text")

    last_error: json.JSONDecodeError | None = None
    for start in candidate_starts:
        try:
            return json.loads(_extract_first_json_object(s[start:]))
        except json.JSONDecodeError as exc:
            last_error = exc

    if last_error is not None:
        raise last_error
    raise ValueError("No JSON object found in text")
