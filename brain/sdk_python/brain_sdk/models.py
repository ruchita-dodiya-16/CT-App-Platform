"""Wire shapes mirrored from brain-api / brain-assembler."""

from __future__ import annotations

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
    score: float
    band: Literal["ready", "warn", "blocked"]
    plan_check_pass_rate: float
    risk_score: float
    human_review_coverage: float
    precedent_safety: float
    sample_sizes: dict[str, int] = Field(default_factory=dict)
    computed_at: str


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
