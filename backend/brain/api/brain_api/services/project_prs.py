from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from linkers._impact import compute_blast_radius_factor as _compute_blast_radius_factor
from linkers._impact import compute_impact_weight as _compute_impact_weight

TierStr = Literal["tier_0", "tier_1", "tier_2", "tier_3", "unknown"]


class ImpactInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    service_criticality: TierStr
    files_changed: int = Field(ge=0)
    loc_changed: int = Field(ge=0)
    is_policy_blocked: bool


def compute_impact_weight(inputs: ImpactInputs) -> float:
    return _compute_impact_weight(
        service_criticality=inputs.service_criticality,
        files_changed=inputs.files_changed,
        loc_changed=inputs.loc_changed,
        is_policy_blocked=inputs.is_policy_blocked,
    )


class BlastRadiusInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    files_changed: int = Field(ge=0)
    loc_changed: int = Field(ge=0)


def compute_blast_radius_factor(inputs: BlastRadiusInputs) -> float:
    return _compute_blast_radius_factor(
        files_changed=inputs.files_changed,
        loc_changed=inputs.loc_changed,
    )


class ChangeSnapshotRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    change_id: str
    score: int = Field(ge=0, le=100)
    score_unit: float = Field(ge=0.0, le=1.0)
    band: Literal["ready", "warn", "blocked"]
    confidence: float = Field(ge=0.0, le=1.0)
    impact_weight: float = Field(ge=0.0)
    evidence_completeness: float = Field(ge=0.0, le=1.0)
    change_status: Literal["intent", "open", "merged", "closed", "rolled_back"]
    is_policy_blocked: bool


class ProjectPRSReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_id: str
    org_id: int
    window_start: datetime
    window_end: datetime
    n_changes: int
    weights_version: str
    weighting_basis: Literal["service_criticality+blast_radius+policy_block"]
    evidence_completeness_mean: float


class ProjectPRSResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    project_score: float = Field(ge=0.0, le=100.0)
    open_pr_exposure: float = Field(ge=0.0, le=100.0)
    receipt: ProjectPRSReceipt


def _weighted_mean(rows: Sequence[ChangeSnapshotRow]) -> float:
    total_weight = sum(row.impact_weight for row in rows)
    if total_weight <= 0:
        return 0.0
    return sum(row.score * row.impact_weight for row in rows) / total_weight


def compute_project_prs(
    *,
    rows: Sequence[ChangeSnapshotRow],
    receipt_meta: ProjectPRSReceipt,
) -> ProjectPRSResult:
    if not rows:
        raise ValueError("rows must not be empty")
    open_rows = [row for row in rows if row.change_status == "open"]
    return ProjectPRSResult(
        project_score=_weighted_mean(rows),
        open_pr_exposure=_weighted_mean(open_rows) if open_rows else 0.0,
        receipt=receipt_meta.model_copy(
            update={
                "n_changes": len(rows),
                "evidence_completeness_mean": sum(
                    row.evidence_completeness for row in rows
                )
                / len(rows),
            }
        ),
    )
