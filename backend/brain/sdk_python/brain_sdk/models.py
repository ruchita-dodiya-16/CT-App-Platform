"""Wire shapes mirrored from brain-api / brain-assembler."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AgentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: Literal["cursor", "claude_code", "antigravity", "custom"]
    version: str | None = None
    prompt_version: str | None = None
    human_in_the_loop: bool = False


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal[
        "code_edit", "shell_command", "pr_merge", "deploy", "policy_write", "custom"
    ]
    summary: str
    diff_unified: str | None = None
    files: list[str] = Field(default_factory=list)
    commands: list[str] = Field(default_factory=list)
    target_env: Literal["prod", "staging"] | None = None
    evidence: str | None = None


class VerifyReason(BaseModel):
    code: str
    atom_id: str | None = None
    severity: Literal["low", "medium", "high", "critical"]
    evidence: str


class VerifyResult(BaseModel):
    verification_id: str
    change_id: str
    verdict: Literal["approve", "warn", "block"]
    score: float
    reasons: list[VerifyReason]
    precedent: list[dict[str, Any]] = Field(default_factory=list)
    narrative: str | None = None
    provenance: dict[str, Any] = Field(default_factory=dict)
    degraded: bool = False


class ReadinessSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int
    score_unit: float
    band: Literal["ready", "warn", "blocked"]
    confidence: float
    weights_version: str
    components: dict[str, float] = Field(default_factory=dict)
    weights: dict[str, float] = Field(default_factory=dict)
    sample_sizes: dict[str, int] = Field(default_factory=dict)
    freshness: dict[str, float] = Field(default_factory=dict)
    reasons: list[dict[str, Any]] = Field(default_factory=list)
    contradictions: list[dict[str, Any]] = Field(default_factory=list)
    precedents: list[dict[str, Any]] = Field(default_factory=list)
    evidence_atom_ids: list[str] = Field(default_factory=list)
    degraded: bool = False
    computed_at: datetime
    snapshot_atom_id: str | None = None


class ReadinessHistory(BaseModel):
    change_id: str
    items: list[dict[str, Any]] = Field(default_factory=list)
    next_cursor: datetime | None = None


class ReadinessPreview(ReadinessSnapshot):
    snapshot_atom_id: None = None
    triggering_event_kind: Literal["preview"] = "preview"


class ReadinessExplain(ReadinessSnapshot):
    narrative: str | None = None


class ContextItem(BaseModel):
    atom_id: str
    type: str
    summary: str | None = None
    score: float | None = None


class ContextBundle(BaseModel):
    model_config = ConfigDict(extra="ignore")
    strategy: str
    items: list[ContextItem] = Field(default_factory=list)
    tokens_used: int = 0
    degraded: bool = False
    provenance: dict[str, Any] = Field(default_factory=dict)


class AssembleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy: Literal[
        "pr_review",
        "ide_guidance",
        "phase3_drift",
        "governance",
        "slack_qa",
        "change_view",
        "agent_verify",
    ]
    org_id: int
    change_id: str | None = None
    pr_id: str | None = None
    query: str | None = None
    files: list[str] = Field(default_factory=list)
    budget_tokens: int = 8000
