"""
Normalized PR analysis data structures.

Wraps pr_analysis_threat_model.json into a stable internal representation
with findings categorized by their PR status (introduced, modified, mitigated, new).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class PRFinding:
    """One finding from the PR analysis threat model."""

    title: str
    threat_description: str
    categories: list[str]
    archetype: str
    severity: str
    confidence: float
    locations: list[dict[str, Any]]
    evidence: str
    attack: dict[str, Any]
    exploit: str
    impact: str
    fix: str
    pr_status: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NormalizedPRAnalysis:
    """Stable representation of a PR's security impact.

    Findings are split by pr_status for downstream drift computation.
    """

    project_id: int
    generated_at: str
    repositories: list[dict[str, str]]
    findings: list[PRFinding]
    introduced: list[PRFinding] = field(default_factory=list)
    modified: list[PRFinding] = field(default_factory=list)
    mitigated: list[PRFinding] = field(default_factory=list)
    new_findings: list[PRFinding] = field(default_factory=list)
    severity_distribution: dict[str, int] = field(default_factory=dict)
    total_findings: int = 0
    loaded: bool = True
    errors: list[str] = field(default_factory=list)

    @property
    def has_findings(self) -> bool:
        return bool(self.findings)

    @property
    def added_count(self) -> int:
        return len(self.introduced) + len(self.new_findings)

    @property
    def risk_increasing_findings(self) -> list[PRFinding]:
        return self.introduced + self.new_findings + self.modified

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "generated_at": self.generated_at,
            "repositories": self.repositories,
            "findings": [f.to_dict() for f in self.findings],
            "introduced_count": len(self.introduced),
            "modified_count": len(self.modified),
            "mitigated_count": len(self.mitigated),
            "new_count": len(self.new_findings),
            "severity_distribution": self.severity_distribution,
            "total_findings": self.total_findings,
            "loaded": self.loaded,
            "errors": self.errors,
        }
