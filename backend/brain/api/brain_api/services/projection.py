from __future__ import annotations

from typing import Literal

from brain_core.atoms.readiness import ReadinessReason
from pydantic import BaseModel, ConfigDict, Field

from brain_api.services.project_prs import ChangeSnapshotRow


class ProjectionInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_rows: list[ChangeSnapshotRow]
    candidate: ChangeSnapshotRow
    candidate_reasons: list[ReadinessReason]
    candidate_band: Literal["ready", "warn", "blocked"]
    candidate_confidence: float
    has_critical_risk: bool
    has_kev_critical: bool
    has_tier0_autonomous: bool
    missing_critical_evidence: bool
    confidence_high_threshold: float = 0.60
    confidence_low_threshold: float = 0.30


GateRec = Literal["READY", "NEEDS_REVIEW", "NOT_READY"]


class ProjectionResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_score_now: float
    project_score_if_merged: float
    delta: float
    change_score: int
    impact_weight: float
    top_reason_codes: list[str] = Field(max_length=5)
    gate_recommendation: GateRec


def _weighted_mean(rows: list[ChangeSnapshotRow]) -> float:
    total_weight = sum(row.impact_weight for row in rows)
    if total_weight <= 0:
        return 0.0
    return sum(row.score * row.impact_weight for row in rows) / total_weight


def derive_gate_recommendation(inp: ProjectionInputs) -> GateRec:
    medium_reasons = [reason for reason in inp.candidate_reasons if reason.severity == "medium"]
    if inp.candidate_band == "blocked":
        return "NOT_READY"
    if any(reason.severity == "critical" for reason in inp.candidate_reasons):
        return "NOT_READY"
    if inp.candidate.is_policy_blocked:
        return "NOT_READY"
    if inp.has_tier0_autonomous:
        return "NOT_READY"
    if inp.has_kev_critical:
        return "NOT_READY"
    if inp.candidate_band == "warn":
        return "NEEDS_REVIEW"
    if inp.candidate_confidence < inp.confidence_low_threshold:
        return "NEEDS_REVIEW"
    if inp.missing_critical_evidence:
        return "NEEDS_REVIEW"
    if len(medium_reasons) == 1:
        return "NEEDS_REVIEW"
    if (
        inp.candidate_band == "ready"
        and inp.candidate_confidence >= inp.confidence_high_threshold
        and not inp.candidate.is_policy_blocked
        and not inp.has_critical_risk
    ):
        return "READY"
    return "NEEDS_REVIEW"


def compute_projection(inp: ProjectionInputs) -> ProjectionResult:
    severity_rank = {"critical": 3, "high": 2, "medium": 1, "low": 0, "info": -1}
    sorted_reason_codes = [
        reason.code
        for reason in sorted(
            inp.candidate_reasons,
            key=lambda reason: (-severity_rank[reason.severity], reason.code),
        )
    ][:5]
    project_score_now = _weighted_mean(inp.project_rows)
    merged_rows = [*inp.project_rows, inp.candidate]
    project_score_if_merged = _weighted_mean(merged_rows)
    delta = project_score_if_merged - project_score_now
    return ProjectionResult(
        project_score_now=project_score_now,
        project_score_if_merged=project_score_if_merged,
        delta=delta,
        change_score=inp.candidate.score,
        impact_weight=inp.candidate.impact_weight,
        top_reason_codes=sorted_reason_codes,
        gate_recommendation=derive_gate_recommendation(inp),
    )
