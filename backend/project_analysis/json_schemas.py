"""
JSON Schema contracts for Project Analysis stage artifacts.

All schemas are defined in canonical_schemas.py (single source of truth).
This module re-exports them for backward compatibility.
"""

from __future__ import annotations

from project_analysis.canonical_schemas import (
    ARCHITECTURE_SCHEMA,
    SCHEMA_REGISTRY,
    SUB_AGENT_OUTPUT_SCHEMA,
    SUPERVISOR_AGGREGATE_SCHEMA,
    SYSTEM_GRAPH_SCHEMA,
    VERIFIED_THREAT_MODEL_SCHEMA,
)

__all__ = [
    "ARCHITECTURE_SCHEMA",
    "FINAL_REPORT_OUTPUT_SCHEMA",
    "SCHEMA_REGISTRY",
    "SUB_AGENT_OUTPUT_SCHEMA",
    "SUPERVISOR_AGGREGATE_SCHEMA",
    "SYSTEM_GRAPH_SCHEMA",
    "VERIFIED_THREAT_MODEL_SCHEMA",
]
