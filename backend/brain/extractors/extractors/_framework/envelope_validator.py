"""JSON Schema-based envelope validator for raw.* topics.

Each extractor invokes :func:`validate_envelope` against its topic schema
(under ``backend/brain/extractors/_framework/schemas/<topic>.json``)
before running its ``parse`` logic. Schema drift therefore lands in DLQ
with a structured reason instead of silently producing malformed atoms.

The schemas are co-located with the producer-side contract docs at
``backend/brain/extractors/_framework/envelope_contract.md`` (note the
single ``_framework`` segment — this is intentionally outside the
runtime ``extractors._framework`` Python package so the contract is
language-agnostic).

Loaded schemas are cached in-process. ``$ref`` resolution is local-only
(``./_base.json``); we do not fetch over HTTP at runtime.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft7Validator, RefResolver

# Schema files live alongside the contract markdown at the repo level:
#   backend/brain/extractors/_framework/schemas/raw.*.json
#
# This file lives at:
#   backend/brain/extractors/extractors/_framework/envelope_validator.py
#
# So we hop two levels up and into the sibling ``_framework`` dir.
_SCHEMAS_DIR = (
    Path(__file__).resolve().parent.parent.parent / "_framework" / "schemas"
)


@lru_cache(maxsize=32)
def _load_schema(topic: str) -> dict[str, Any]:
    """Load and cache the JSON schema for ``topic``.

    Raises :class:`FileNotFoundError` when the schema file is missing —
    callers should treat that as a programmer error, not an envelope
    error.
    """
    schema_path = _SCHEMAS_DIR / f"{topic}.json"
    return json.loads(schema_path.read_text("utf-8"))


def _build_validator(topic: str) -> Draft7Validator:
    """Build a Draft-07 validator with a local-only ``$ref`` resolver."""
    schema = _load_schema(topic)
    base_uri = f"file://{_SCHEMAS_DIR}/"
    store: dict[str, Any] = {
        # Pre-load the shared base schema so ``$ref: "./_base.json"``
        # resolves without touching the filesystem on every call.
        f"{base_uri}_base.json": _load_schema("_base"),
    }
    resolver = RefResolver(base_uri=base_uri, referrer=schema, store=store)
    return Draft7Validator(schema, resolver=resolver)


def validate_envelope(topic: str, envelope: Mapping[str, Any]) -> list[str]:
    """Validate ``envelope`` against the schema for ``topic``.

    Returns a list of human-readable error strings; empty means valid.
    Never raises for envelope-level violations — that is the caller's
    decision (DLQ vs. log + accept).
    """
    try:
        validator = _build_validator(topic)
    except FileNotFoundError:
        return [f"missing schema for topic={topic}"]
    errs: list[str] = []
    for err in validator.iter_errors(dict(envelope)):
        path = "/".join(str(p) for p in err.absolute_path) or "/"
        errs.append(f"{path}: {err.message}")
    return errs


def is_valid(topic: str, envelope: Mapping[str, Any]) -> bool:
    """Boolean convenience wrapper around :func:`validate_envelope`."""
    return not validate_envelope(topic, envelope)


__all__ = ["validate_envelope", "is_valid"]
