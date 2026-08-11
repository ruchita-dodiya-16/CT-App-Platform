"""Best-effort JSON object extraction from LLM text."""

from __future__ import annotations

import json
from typing import Any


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

    raise ValueError("No JSON object found in model output")


def parse_json_object(text: str) -> dict[str, Any]:
    """Parse the first balanced JSON object found in model output."""
    s = text.strip()
    candidate_starts = [index for index, char in enumerate(s) if char == "{"]
    if not candidate_starts:
        raise ValueError("No JSON object found in model output")

    last_error: json.JSONDecodeError | None = None
    for start in candidate_starts:
        try:
            return json.loads(_extract_first_json_object(s[start:]))
        except json.JSONDecodeError as exc:
            last_error = exc

    if last_error is not None:
        raise last_error
    raise ValueError("No JSON object found in model output")
