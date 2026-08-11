"""ChangeAtom — V1's umbrella primitive (ADR-013).

A `Change` is a long-lived, append-only `ChangeAtom` with a deterministic ULID,
present from the first `secure_intent` through PR -> CI -> deploy -> incident.
The umbrella over the existing atom model — not a re-platform.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from brain_core.atoms.base import BaseAtom, _now
from brain_core.atoms.types import AtomType

ChangeStatus = Literal[
    "intent",
    "planning",
    "implementing",
    "reviewing",
    "deployed",
    "incident_open",
    "closed",
]

ChangeOrigin = Literal[
    "secure_intent",
    "branch_name",
    "git_trailer",
    "pr_marker",
    "similarity_match",
    "incident_backlink",
]

ReadinessBand = Literal["ready", "warn", "blocked"]


class ReadinessComponents(BaseModel):
    """4-component breakdown of `ChangeAtom.readiness_score`. Addendum §2.1."""

    model_config = ConfigDict(frozen=True)

    plan_check_pass_rate: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    risk_score: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0
    human_review_coverage: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    precedent_safety: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0
    sample_sizes: dict[str, int] = Field(default_factory=dict)


class ChangePayload(BaseModel):
    """Strongly-typed payload for `ChangeAtom`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str | None = None
    status: ChangeStatus = "intent"
    origin: ChangeOrigin = "secure_intent"
    primary_owner: str | None = None  # PersonAtom id; resolved by ownership_linker.
    affected_services: list[str] = Field(default_factory=list)
    last_event_at: datetime = Field(default_factory=_now)

    # Denormalized counts (refreshed by change_edge_linker).
    decision_count: int = 0
    risk_count: int = 0
    risk_count_critical: int = 0
    feedback_count: int = 0
    agent_action_count: int = 0
    verification_count: int = 0

    # Readiness roll-up — addendum §2.1.
    readiness_score: Annotated[float, Field(ge=0.0, le=1.0)] = 0.0
    readiness_band: ReadinessBand = "warn"
    readiness_components: ReadinessComponents = Field(default_factory=ReadinessComponents)
    readiness_computed_at: datetime = Field(default_factory=_now)


class ChangeAtom(BaseAtom):
    """The umbrella primitive. `change_id == self.id` for self-reference."""

    type: Literal[AtomType.CHANGE] = AtomType.CHANGE
    payload: ChangePayload  # type: ignore[assignment]

    @model_validator(mode="after")
    def _self_reference(self) -> ChangeAtom:
        if self.change_id is None:
            object.__setattr__(self, "change_id", self.id)
        elif self.change_id != self.id:
            from brain_core.errors import AtomValidationError

            raise AtomValidationError(
                f"ChangeAtom.change_id must equal id ({self.id}); got {self.change_id}."
            )
        if self.change_id_confidence != 1.0:
            object.__setattr__(self, "change_id_confidence", 1.0)
        return self
