"""JSON Schema validator for generic connector YAML configs.

Validates at upload AND at runtime. Configs that fail are rejected with a
detailed error path; this is the only schema-validation hook in the system,
so we never `eval()` or `exec()` user input.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
from jsonschema import Draft202012Validator

_SCHEMA_PATH = Path(__file__).parent / "configs" / "_schemas" / "connector.schema.json"
_SCHEMA: dict[str, Any] | None = None


def _load_schema() -> dict[str, Any]:
    global _SCHEMA
    if _SCHEMA is None:
        _SCHEMA = json.loads(_SCHEMA_PATH.read_text("utf-8"))
    return _SCHEMA


def validate_config(config: dict[str, Any]) -> list[str]:
    """Returns a list of human-readable error strings; empty == valid."""
    schema = _load_schema()
    validator = Draft202012Validator(schema)
    errs: list[str] = []
    for err in validator.iter_errors(config):
        path = "/".join(str(p) for p in err.absolute_path) or "/"
        errs.append(f"{path}: {err.message}")
    return errs


def validate_or_raise(config: dict[str, Any]) -> None:
    errs = validate_config(config)
    if errs:
        raise jsonschema.ValidationError("\n".join(errs))
