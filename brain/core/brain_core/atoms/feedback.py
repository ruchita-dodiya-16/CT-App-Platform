"""FeedbackAtom — closes the loop for the Continuous Learning subsystem."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class FeedbackPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    target_atom_id: str  # the atom being rated
    actor: str  # PersonAtom id or "agent:<id>"
    surface: Literal["slack", "ide", "pr_review", "frontend", "api"] = "frontend"
    verdict: Literal[
        "true_positive",
        "false_positive",
        "useful",
        "not_useful",
        "approve",
        "reject",
        "thumbs_up",
        "thumbs_down",
    ]
    weight: float = 1.0  # weighted by RBAC / role
    comment: str | None = None  # PII-scrubbed
    extras: dict[str, str] = Field(default_factory=dict)


class FeedbackAtom(BaseAtom):
    type: Literal[AtomType.FEEDBACK] = AtomType.FEEDBACK
    payload: FeedbackPayload  # type: ignore[assignment]


__all__ = ["FeedbackAtom", "FeedbackPayload"]
