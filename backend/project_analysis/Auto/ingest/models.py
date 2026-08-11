"""Canonical UnifiedFinding model for the ingest layer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class UnifiedFinding:
    """Scanner-agnostic finding produced by the ingest normalizer.

    Every supported scanner format (SARIF, OSV JSON, internal threat-model JSON)
    is converted into this shape. The ``id`` is deterministic — identical inputs
    always produce the same ID so deduplication across sources is possible.

    Fields marked ``raw`` preserve the original scanner payload for traceability.
    """

    id: str
    source: str
    source_format: str
    title: str
    description: str
    severity: str
    normalized_severity: str

    # Identity
    rule_id: str = ""
    cve_id: str = ""
    osv_id: str = ""
    ghsa_id: str = ""

    # Location (code findings)
    file_path: str = ""
    start_line: int | None = None
    end_line: int | None = None
    start_column: int | None = None
    end_column: int | None = None

    # Repository context (future graph join keys)
    repo: str = ""
    commit_sha: str = ""

    # Dependency info (SCA findings)
    package_name: str = ""
    package_version: str = ""
    ecosystem: str = ""

    fingerprint: str = ""
    tags: tuple[str, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)


SEVERITY_ORDER = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")

_SEVERITY_MAP: dict[str, str] = {
    "critical": "CRITICAL",
    "high": "HIGH",
    "medium": "MEDIUM",
    "moderate": "MEDIUM",
    "low": "LOW",
    "info": "INFO",
    "informational": "INFO",
    "note": "INFO",
    "warning": "MEDIUM",
    "error": "HIGH",
    "none": "INFO",
}


def normalize_severity(raw: str) -> str:
    """Map any scanner severity string to CRITICAL/HIGH/MEDIUM/LOW/INFO."""
    return _SEVERITY_MAP.get(raw.strip().lower(), "INFO")
