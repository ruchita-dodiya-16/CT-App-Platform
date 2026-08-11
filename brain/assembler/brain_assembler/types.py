"""Wire shapes shared by every strategy."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Strategy = Literal[
    "pr_review",
    "ide_guidance",
    "phase3_drift",
    "governance",
    "slack_qa",
    "change_view",
    "agent_verify",
    "compliance_evidence",
]


class AssembleRequest(BaseModel):
    org_id: int = Field(..., ge=1)
    strategy: Strategy
    actor: str
    inputs: dict[str, Any] = Field(default_factory=dict)


class Provenance(BaseModel):
    model_config = ConfigDict(frozen=True)
    atom_id: str
    source_system: str
    confidence: float
    snippet: str | None = None


class ContextItem(BaseModel):
    model_config = ConfigDict(frozen=True)
    atom_id: str
    type: str
    summary: str | None = None
    score: float = 0.0
    rerank_score: float | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class ContextBundle(BaseModel):
    org_id: int
    strategy: Strategy
    items: list[ContextItem] = Field(default_factory=list)
    provenance: list[Provenance] = Field(default_factory=list)
    extras: dict[str, Any] = Field(default_factory=dict)
    tokens_used: int = 0
    latency_ms: int = 0
    cache_hit: bool = False
    degraded: bool = False
    cite_atom_ids: list[str] = Field(default_factory=list)
