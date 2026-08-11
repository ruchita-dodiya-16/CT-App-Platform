"""Neo4j stores atom `payload` as JSON string (nested maps are not valid property maps)."""

from __future__ import annotations

import json
from typing import Any

from neo4j.time import Date, DateTime, Duration, Time


def decode_stored_payload(record: dict[str, Any]) -> dict[str, Any]:
    """If ``payload`` was stored as a JSON string, decode it for API responses."""
    p = record.get("payload")
    if isinstance(p, str):
        try:
            return {**record, "payload": json.loads(p)}
        except json.JSONDecodeError:
            return {**record, "payload": {}}
    return record


def _wire_value(v: Any) -> Any:
    """Convert Neo4j temporal / duration driver values to JSON-serializable types."""
    if isinstance(v, (DateTime, Date, Time)):
        return v.iso_format()
    if isinstance(v, Duration):
        return str(v)
    if isinstance(v, dict):
        return {k: _wire_value(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_wire_value(x) for x in v]
    if isinstance(v, tuple):
        return [_wire_value(x) for x in v]
    return v


def wire_ready_record(record: dict[str, Any]) -> dict[str, Any]:
    """Decode string ``payload`` and normalize driver types for HTTP JSON."""
    return _wire_value(decode_stored_payload(record))
