"""AgentAtom — captures cost / latency / prompt version per agent run."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class AgentPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_id: str  # stable per-agent identifier
    kind: Literal["cursor", "claude_code", "antigravity", "custom", "ci", "bot"] = "custom"
    version: str | None = None
    prompt_version: str | None = None  # sha256 of prompt template
    model: str | None = None  # claude-sonnet, gpt-4o, etc.
    surface: Literal["ide", "ci", "pr_bot", "slack", "api", "other"] = "ide"
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    human_in_the_loop: bool = False
    summary: str | None = None
    parent_run_id: str | None = None
    notes: list[str] = Field(default_factory=list)


class AgentAtom(BaseAtom):
    type: Literal[AtomType.AGENT] = AtomType.AGENT
    payload: AgentPayload  # type: ignore[assignment]


__all__ = ["AgentAtom", "AgentPayload"]
