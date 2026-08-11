"""Decision / Review / Merge atoms — feed the Decision Ledger query API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class DecisionPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    summary: str
    rationale: str
    alternatives_considered: list[str] = Field(default_factory=list)
    topic: str | None = None  # for /decisions?service=&topic=
    service: str | None = None
    actor: str  # PersonAtom id or "agent:<id>"
    repo: str | None = None
    pr_number: int | None = None
    pr_url: str | None = None
    files: list[str] = Field(default_factory=list)
    original_change_id: str | None = None
    kind: Literal[
        "pr_open",
        "pr_merge",
        "ide_decision",
        "design_doc",
        "manual",
        "rollback",
        "other",
    ] = "pr_open"


class DecisionAtom(BaseAtom):
    type: Literal[AtomType.DECISION] = AtomType.DECISION
    payload: DecisionPayload  # type: ignore[assignment]


class ReviewPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reviewer: str  # PersonAtom id
    verdict: Literal["approve", "request_changes", "comment"]
    summary: str
    repo: str | None = None
    pr_number: int | None = None
    is_human: bool = True

    # EU AI Act Art.14 — meaningful human oversight evidence
    review_duration_ms: int = 0
    review_depth: Literal[
        "unknown", "diff_viewed", "context_viewed", "full_review"
    ] = "unknown"

    @property
    def rubber_stamp_risk(self) -> bool:
        """True when a human review appears too short to be meaningful (<30s)."""
        return self.review_duration_ms > 0 and self.review_duration_ms < 30_000


class ReviewAtom(BaseAtom):
    type: Literal[AtomType.REVIEW] = AtomType.REVIEW
    payload: ReviewPayload  # type: ignore[assignment]


class MergePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    repo: str
    pr_number: int
    merged_by: str
    merge_commit_sha: str
    target_branch: str
    fast_forward: bool = False


class MergeAtom(BaseAtom):
    type: Literal[AtomType.MERGE] = AtomType.MERGE
    payload: MergePayload  # type: ignore[assignment]


__all__ = [
    "DecisionAtom",
    "DecisionPayload",
    "MergeAtom",
    "MergePayload",
    "ReviewAtom",
    "ReviewPayload",
]
