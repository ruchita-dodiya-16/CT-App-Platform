"""
Drift computation result data structures.

Captures how a project's security posture changed between the baseline
and a PR, including severity deltas and individual finding movements.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class DriftFinding:
    """A finding that contributes to security drift."""

    title: str
    severity: str
    pr_status: str
    threat_description: str
    categories: list[str]
    confidence: float
    impact: str
    fix: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SeverityDelta:
    """Net change in finding counts per severity level."""

    critical: int = 0
    high: int = 0
    medium: int = 0
    low: int = 0

    @property
    def has_critical_increase(self) -> bool:
        return self.critical > 0

    @property
    def has_high_increase(self) -> bool:
        return self.high > 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass
class DriftResult:
    """Complete drift analysis between baseline and PR.

    Deterministic and explainable — every field is derived from
    comparing baseline findings against PR-level deltas.
    """

    project_id: int
    baseline_finding_count: int
    pr_finding_count: int
    added_findings: list[DriftFinding]
    modified_findings: list[DriftFinding]
    mitigated_findings: list[DriftFinding]
    severity_delta: SeverityDelta
    risk_score_before: int
    risk_score_after: int
    net_risk_delta: int
    risk_direction: str
    computed_at: str
    errors: list[str] = field(default_factory=list)

    @property
    def has_drift(self) -> bool:
        return bool(self.added_findings or self.modified_findings or self.mitigated_findings)

    @property
    def added_count(self) -> int:
        return len(self.added_findings)

    @property
    def mitigated_count(self) -> int:
        return len(self.mitigated_findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "baseline_finding_count": self.baseline_finding_count,
            "pr_finding_count": self.pr_finding_count,
            "added_findings": [f.to_dict() for f in self.added_findings],
            "modified_findings": [f.to_dict() for f in self.modified_findings],
            "mitigated_findings": [f.to_dict() for f in self.mitigated_findings],
            "severity_delta": self.severity_delta.to_dict(),
            "risk_score_before": self.risk_score_before,
            "risk_score_after": self.risk_score_after,
            "net_risk_delta": self.net_risk_delta,
            "risk_direction": self.risk_direction,
            "computed_at": self.computed_at,
            "has_drift": self.has_drift,
            "added_count": self.added_count,
            "mitigated_count": self.mitigated_count,
            "errors": self.errors,
        }
