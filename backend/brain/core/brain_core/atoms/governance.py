"""GovernanceTraceAtom — every governance verdict becomes one of these.

Includes plan-checks (V1 surrogate for `PlanAtom` revisions, per ADR-013).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.threat import Severity
from brain_core.atoms.types import AtomType


class GovernanceTracePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str  # PolicyAtom id
    verdict: Literal["pass", "warn", "block", "skip"]
    severity: Severity = "low"
    actor: str  # PersonAtom id or "agent:<id>"
    surface: Literal["plan_check", "ide_hook", "pr_check", "ci", "manual", "other"] = "ide_hook"
    summary: str
    rationale: str | None = None
    repo: str | None = None
    paths: list[str] = Field(default_factory=list)
    pr_number: int | None = None
    ci_run_id: str | None = None
    pipeline: str | None = None
    passed: int | None = None
    failed: int | None = None
    duration_s: int | None = None
    extras: dict[str, Any] = Field(default_factory=dict)
    score: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0


class GovernanceTraceAtom(BaseAtom):
    type: Literal[AtomType.GOVERNANCE_TRACE] = AtomType.GOVERNANCE_TRACE
    payload: GovernanceTracePayload  # type: ignore[assignment]


__all__ = ["GovernanceTraceAtom", "GovernanceTracePayload"]
