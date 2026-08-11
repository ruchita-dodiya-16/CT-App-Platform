"""
Severity scoring utilities for Phase 3 drift and recommendation logic.

Scoring aligned with ``project_analysis.constants.SEVERITY_SCORE_MAP``.
"""

from __future__ import annotations

from typing import Any, Iterable

SEVERITY_SCORES: dict[str, int] = {
    "critical": 5,
    "high": 4,
    "medium": 3,
    "low": 2,
    "info": 1,
}

SEVERITY_ORDER: list[str] = ["critical", "high", "medium", "low"]


def severity_score(severity: str) -> int:
    """Map a severity label to its numeric score (0 if unknown)."""
    return SEVERITY_SCORES.get(severity.strip().lower(), 0)


def compute_severity_distribution(findings: Iterable[Any]) -> dict[str, int]:
    """Count findings per severity level.

    Accepts dicts (``finding["severity"]``) or objects (``finding.severity``).
    """
    dist: dict[str, int] = {s: 0 for s in SEVERITY_ORDER}
    for f in findings:
        sev = _extract_severity(f)
        if sev in dist:
            dist[sev] += 1
    return dist


def compute_risk_score(findings: Iterable[Any]) -> int:
    """Sum severity scores across all findings."""
    total = 0
    for f in findings:
        total += severity_score(_extract_severity(f))
    return total


def compute_risk_score_from_findings(findings: Iterable[Any]) -> int:
    """Alias kept for schema property access."""
    return compute_risk_score(findings)


def highest_severity(findings: Iterable[Any]) -> str:
    """Return the highest severity label present, or ``'low'`` if empty."""
    best = 0
    best_label = "low"
    for f in findings:
        sev = _extract_severity(f)
        s = severity_score(sev)
        if s > best:
            best = s
            best_label = sev
    return best_label


def severity_label(score: int) -> str:
    """Reverse-map a numeric score to a severity label."""
    for label, s in SEVERITY_SCORES.items():
        if s == score:
            return label
    return "unknown"


def _extract_severity(finding: Any) -> str:
    """Extract normalized severity string from a dict or dataclass."""
    if isinstance(finding, dict):
        return str(finding.get("severity", "")).strip().lower()
    return str(getattr(finding, "severity", "")).strip().lower()
