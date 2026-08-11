"""ProvenanceAtom — full agent action lineage for compliance evidence.

Records the complete causal chain for every agent action: which agent acted,
what context was consumed, which policies were evaluated, what was produced,
and who reviewed it. Enables SOC 2, ISO 27001, and EU AI Act evidence
collection via graph traversal.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType
from brain_core.errors import AtomValidationError


class ProvenancePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Identity
    agent_id: str
    agent_kind: Literal[
        "cursor", "claude_code", "antigravity", "custom", "ci", "bot"
    ] = "custom"
    agent_version: str | None = None

    # What prompted this action
    trigger: Literal[
        "ide_hook",
        "pr_event",
        "ci_pipeline",
        "slack_command",
        "scheduled",
        "human_request",
        "agent_chain",
    ]
    trigger_ref: str | None = None

    # Context consumed
    prompt_template_hash: str
    prompt_template_version: str
    policy_ids_active: list[str] = Field(default_factory=list)
    context_atom_ids: list[str] = Field(default_factory=list)
    model_id: str
    model_temperature: float | None = None
    retrieval_strategy: str | None = None

    # What was produced
    output_kind: Literal[
        "code_edit",
        "review_comment",
        "pr_approval",
        "deploy_action",
        "policy_update",
        "recommendation",
        "other",
    ]
    output_hash: str
    output_summary: str
    files_touched: list[str] = Field(default_factory=list)

    # Human oversight
    human_reviewer: str | None = None
    human_verdict: Literal[
        "approved", "rejected", "modified", "pending", None
    ] = None
    human_review_timestamp: datetime | None = None
    oversight_model: Literal[
        "human_in_the_loop",
        "human_on_the_loop",
        "human_in_command",
        "autonomous",
    ] = "autonomous"

    # Outcome tracking (filled post-merge via back-link)
    outcome: Literal[
        "merged", "reverted", "incident", "superseded", "pending"
    ] = "pending"
    outcome_ref: str | None = None
    outcome_timestamp: datetime | None = None

    # Cost / performance
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0


class ProvenanceAtom(BaseAtom):
    type: Literal[AtomType.PROVENANCE] = AtomType.PROVENANCE
    payload: ProvenancePayload  # type: ignore[assignment]

    @model_validator(mode="after")
    def _change_id_required(self) -> ProvenanceAtom:
        if not self.change_id:
            raise AtomValidationError(
                "ProvenanceAtom requires a non-null change_id."
            )
        return self


class ComplianceEvidencePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    framework: Literal["soc2", "iso_27001", "eu_ai_act"]
    control_id: str
    control_name: str
    evidence_summary: str
    coverage_pct: Annotated[float, Field(ge=0.0, le=100.0)] = 0.0
    attestation_type: Literal["automated", "human_review_needed"] = "automated"
    provenance_atom_ids: list[str] = Field(default_factory=list)
    gap_description: str | None = None
    narrative: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class ComplianceEvidenceAtom(BaseAtom):
    type: Literal[AtomType.COMPLIANCE_EVIDENCE] = AtomType.COMPLIANCE_EVIDENCE
    payload: ComplianceEvidencePayload  # type: ignore[assignment]


__all__ = [
    "ComplianceEvidenceAtom",
    "ComplianceEvidencePayload",
    "ProvenanceAtom",
    "ProvenancePayload",
]
