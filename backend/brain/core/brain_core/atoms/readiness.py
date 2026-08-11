"""Readiness snapshot atom schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType
from brain_core.errors import AtomValidationError

WEIGHT_KEYS: tuple[str, ...] = (
    "plan_check",
    "ci",
    "risk",
    "human_review",
    "precedent",
    "rollback",
    "antipattern",
    "service_crit",
    "agent_track",
)

ReadinessBand = Literal["ready", "warn", "blocked"]
Polarity = Literal["positive", "negative"]
Severity = Literal["low", "medium", "high", "critical"]
ReasonCode = Literal[
    "agent_low_track_record",
    "service_high_blast_radius",
    "human_review_coverage_low",
    "repeated_antipattern_detected",
    "rollback_history_in_window",
    "policy_violation",
    "introduces_known_risk",
    "kev_match",
    "ci_failed_overriding_priors",
    "ci_missing_for_change",
    "ci_not_configured",
    "service_criticality_missing",
    "novel_change_low_precedent_evidence",
    "novel_org_priors_in_use",
    "massive_refactor_blast_radius",
    "infra_only_pr",
    "tier0_autonomous_block",
    "low_confidence_blocked",
    "contradiction_detected",
    "ai_generated_no_track_record",
    "ci_pass_rate_high",
    "precedent_clean_high",
    "policy_pass_high",
    "human_review_complete",
    "agent_track_record_high",
    "hotfix_override_warn",
]


class ReadinessReason(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: ReasonCode
    severity: Severity
    polarity: Polarity
    weight_contrib: float = Field(ge=0.0, le=1.0)
    evidence: str = Field(max_length=240)
    atom_ids: list[str] = Field(default_factory=list)
    similar_change_id: str | None = None


class ReadinessContradiction(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    between: list[str] = Field(min_length=2, max_length=2)
    note: str = Field(max_length=240)
    atom_ids: list[str] = Field(default_factory=list)
    hard: bool = False


class ReadinessPrecedent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    change_id: str
    similarity: float = Field(ge=0.0, le=1.0)
    outcome: Literal["clean", "incident", "rollback", "unknown"]


class ReadinessSnapshotPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal["readiness.v2"] = "readiness.v2"
    score: int = Field(ge=0, le=100)
    score_unit: float = Field(ge=0.0, le=1.0)
    band: ReadinessBand
    confidence: float = Field(ge=0.0, le=1.0)
    components: dict[str, float]
    weights: dict[str, float]
    weights_version: str
    sample_sizes: dict[str, int]
    freshness: dict[str, float]
    presence: dict[str, bool]
    missing_signals: list[str] = Field(default_factory=list)
    reasons: list[ReadinessReason] = Field(default_factory=list, max_length=8)
    contradictions: list[ReadinessContradiction] = Field(default_factory=list)
    precedents: list[ReadinessPrecedent] = Field(default_factory=list, max_length=5)
    evidence_atom_ids: list[str] = Field(default_factory=list, max_length=64)
    evidence_atom_ids_truncated: bool = False
    evidence_atom_count: int = 0
    triggering_atom_id: str | None = None
    triggering_event_kind: Literal[
        "atom_event",
        "scheduled",
        "preview",
        "admin_recompute",
        "draft",
    ] | None = None
    supersedes: str | None = None
    degraded: bool = False
    degraded_reason: str | None = None
    narrative: str | None = None
    compute_latency_ms: int = 0
    computed_at: datetime
    snapshot_atom_id: str | None = None

    @model_validator(mode="after")
    def _invariants(self) -> "ReadinessSnapshotPayload":
        if set(self.components) != set(WEIGHT_KEYS):
            raise AtomValidationError("components must match readiness WEIGHT_KEYS")
        if set(self.weights) != set(WEIGHT_KEYS):
            raise AtomValidationError("weights must match readiness WEIGHT_KEYS")
        if abs(sum(self.weights.values()) - 1.0) > 1e-6:
            raise AtomValidationError("weights must sum to 1.0")
        if self.score != round(self.score_unit * 100):
            raise AtomValidationError("score must equal round(score_unit * 100)")
        return self


class ReadinessSnapshotAtom(BaseAtom):
    type: Literal[AtomType.READINESS_SNAPSHOT] = AtomType.READINESS_SNAPSHOT
    payload: ReadinessSnapshotPayload  # type: ignore[assignment]


__all__ = [
    "Polarity",
    "ReasonCode",
    "ReadinessBand",
    "ReadinessContradiction",
    "ReadinessPrecedent",
    "ReadinessReason",
    "ReadinessSnapshotAtom",
    "ReadinessSnapshotPayload",
    "Severity",
    "WEIGHT_KEYS",
]
