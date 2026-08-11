"""VerificationAtom — addendum §1.3.

Persists the result of `POST /changes/{id}/verify` so that every customer-side
agent verification is auditable, appears on the Change timeline, and falls
under `GET /agent-actions` automatically.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType
from brain_core.errors import AtomValidationError

VerifyVerdict = Literal["approve", "warn", "block"]
VerifySeverity = Literal["low", "medium", "high", "critical"]
VerifyReasonCode = Literal[
    "policy_violation",
    "introduces_known_risk",
    "decision_precedent_incident",
    "drift_from_intent",
    "no_human_review",
    "agent_low_track_record",
    "other",
]


class VerifyReason(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: VerifyReasonCode
    atom_id: str | None = None  # the cited atom (None for codes like no_human_review)
    severity: VerifySeverity = "medium"
    evidence: str


class VerificationPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str
    agent_kind: Literal["cursor", "claude_code", "antigravity", "custom"] = "custom"
    proposed_action_kind: str
    proposed_action_summary: str
    verdict: VerifyVerdict
    score: Annotated[float, Field(ge=0.0, le=1.0)]
    reasons: list[VerifyReason] = Field(default_factory=list)
    precedent_change_ids: list[str] = Field(default_factory=list)
    explain_used: bool = False
    explain_narrative: str | None = None
    human_in_the_loop: bool = False
    latency_ms: int = 0
    proposed_action_hash: str  # sha256 of the proposed_action JSON, used as cache key


class VerificationAtom(BaseAtom):
    type: Literal[AtomType.VERIFICATION] = AtomType.VERIFICATION
    payload: VerificationPayload  # type: ignore[assignment]

    @model_validator(mode="after")
    def _change_id_required(self) -> VerificationAtom:
        if not self.change_id:
            raise AtomValidationError(
                "VerificationAtom requires a non-null change_id (path-param scoped)."
            )
        return self


__all__ = [
    "VerificationAtom",
    "VerificationPayload",
    "VerifyReason",
    "VerifyReasonCode",
    "VerifySeverity",
    "VerifyVerdict",
]
