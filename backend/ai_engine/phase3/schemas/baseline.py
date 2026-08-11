"""
Normalized baseline data structures.

Wraps the project analysis artifacts (validated_deduplicated_threat_model.json
and architecture.mmd) into a stable internal representation that Phase 3
components can consume repeatedly without re-parsing raw files.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class BaselineFinding:
    """One finding from the validated baseline threat model."""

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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class NormalizedBaseline:
    """Stable snapshot of a project's security baseline.

    Loaded from existing project analysis artifacts without mutation.
    """

    project_id: int
    generated_at: str
    repositories: list[dict[str, str]]
    findings: list[BaselineFinding]
    architecture_mermaid: str
    severity_distribution: dict[str, int]
    total_findings: int
    loaded: bool = True
    errors: list[str] = field(default_factory=list)

    @property
    def has_findings(self) -> bool:
        return bool(self.findings)

    @property
    def risk_score(self) -> int:
        from phase3.utils.severity_utils import compute_risk_score_from_findings

        return compute_risk_score_from_findings(self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "generated_at": self.generated_at,
            "repositories": self.repositories,
            "findings": [f.to_dict() for f in self.findings],
            "architecture_mermaid_length": len(self.architecture_mermaid),
            "severity_distribution": self.severity_distribution,
            "total_findings": self.total_findings,
            "loaded": self.loaded,
            "errors": self.errors,
        }
