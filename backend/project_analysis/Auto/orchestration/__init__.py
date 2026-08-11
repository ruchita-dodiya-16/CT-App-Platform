"""D1-T2 AutoFix engine orchestration v2 — stages, budgets, cancellation, evidence stub."""

from __future__ import annotations

from typing import TYPE_CHECKING

from project_analysis.Auto.orchestration.budget import BudgetManager
from project_analysis.Auto.orchestration.cancellation import CancellationToken, CancelledError
from project_analysis.Auto.orchestration.config import OrchestrationConfigError, OrchestrationPolicy
from project_analysis.Auto.orchestration.evidence import EvidenceProvider
from project_analysis.Auto.orchestration.models import (
    BudgetDecision,
    EvidenceSummary,
    OrchestratedResult,
    PolicyDecision,
    StageResult,
    StageStatus,
)
from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

if TYPE_CHECKING:
    from project_analysis.Auto.orchestration.orchestrator import AutoFixOrchestrator

__all__ = [
    "AutoFixOrchestrator",
    "BudgetDecision",
    "BudgetManager",
    "CancelledError",
    "CancellationToken",
    "EvidenceProvider",
    "EvidenceSummary",
    "OrchestratedResult",
    "OrchestrationConfigError",
    "OrchestrationPolicy",
    "PolicyDecision",
    "StageRecorder",
    "StageResult",
    "StageStatus",
]


def __getattr__(name: str):
    if name == "AutoFixOrchestrator":
        from project_analysis.Auto.orchestration.orchestrator import AutoFixOrchestrator as _AutoFixOrchestrator

        return _AutoFixOrchestrator
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
