"""Typed contracts for AutoFix engine orchestration v2 (D1-T2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from project_analysis.Auto.models import AutoFixResult


class StageStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


# Canonical stage names (string values for JSON stability)
STAGE_CLASSIFY = "classify"
STAGE_PATCH = "patch"
STAGE_VALIDATE = "validate"
STAGE_TIER = "tier"
STAGE_APPLY = "apply"
STAGE_WATCHDOG = "watchdog"

STAGE_ORDER = (
    STAGE_CLASSIFY,
    STAGE_PATCH,
    STAGE_VALIDATE,
    STAGE_TIER,
    STAGE_APPLY,
    STAGE_WATCHDOG,
)


@dataclass
class StageResult:
    stage_name: str
    status: StageStatus
    started_at: str = ""
    ended_at: str = ""
    duration_ms: float = 0.0
    error: str = ""
    warnings: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage_name": self.stage_name,
            "status": self.status.value,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "duration_ms": self.duration_ms,
            "error": self.error,
            "warnings": list(self.warnings),
            "metadata": dict(self.metadata),
        }


@dataclass
class EvidenceSummary:
    owners: list[str] = field(default_factory=list)
    tests_covering: list[str] = field(default_factory=list)
    is_hot_path: bool = False
    dependencies: list[str] = field(default_factory=list)
    prior_autofix_runs: list[str] = field(default_factory=list)
    recent_incidents: list[str] = field(default_factory=list)
    partial: bool = False
    unavailable_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "owners": list(self.owners),
            "tests_covering": list(self.tests_covering),
            "is_hot_path": self.is_hot_path,
            "dependencies": list(self.dependencies),
            "prior_autofix_runs": list(self.prior_autofix_runs),
            "recent_incidents": list(self.recent_incidents),
            "partial": self.partial,
            "unavailable_reason": self.unavailable_reason,
        }


@dataclass
class PolicyDecision:
    name: str
    allowed: bool
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "allowed": self.allowed, "reason": self.reason}


@dataclass
class BudgetDecision:
    budget_type: str
    allowed: bool
    remaining: float | int | None = None
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "budget_type": self.budget_type,
            "allowed": self.allowed,
            "remaining": self.remaining,
            "reason": self.reason,
        }


@dataclass
class OrchestratedResult:
    """Per-finding orchestration outcome wrapping the engine's AutoFixResult."""

    finding_id: str
    autofix_result: AutoFixResult
    stages: list[StageResult] = field(default_factory=list)
    evidence: EvidenceSummary | None = None
    policy_decisions: list[PolicyDecision] = field(default_factory=list)
    budget_decisions: list[BudgetDecision] = field(default_factory=list)
    watchdog_window_id: str | None = None
    watchdog_status: str = "not_configured"
    cancelled: bool = False
    final_status: str = "completed"

    def to_dict(self) -> dict[str, Any]:
        base = self.autofix_result.to_dict()
        orch: dict[str, Any] = {
            "finding_id": self.finding_id,
            "final_status": self.final_status,
            "cancelled": self.cancelled,
            "stages": [s.to_dict() for s in self.stages],
            "policy_decisions": [p.to_dict() for p in self.policy_decisions],
            "budget_decisions": [b.to_dict() for b in self.budget_decisions],
            "watchdog_window_id": self.watchdog_window_id,
            "watchdog_status": self.watchdog_status,
        }
        if self.evidence is not None:
            orch["evidence"] = self.evidence.to_dict()
        meta = dict(base.get("metadata") or {})
        meta["orchestration"] = orch
        base["metadata"] = meta
        return base
