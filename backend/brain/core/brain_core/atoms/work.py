"""Work-tracking atoms — Ticket / Epic / Sprint / OKR / RoadmapItem.

These canonicalise the issue-tracker universe: Jira, Linear, Asana,
GitHub-issues, productboard, etc. A plugin emits envelopes to
``raw.ticket`` and the ``ticket_extractor`` turns them into typed atoms
that downstream features (PR comment, Release Readiness, Slack, Ask
the Brain) consume via the ``work`` slice of :class:`BrainContextBundle`.

See brain-context-contract plan §3.1.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType

TicketStatus = Literal[
    "open",
    "in_progress",
    "blocked",
    "in_review",
    "done",
    "cancelled",
    "deferred",
]


class TicketPayload(BaseModel):
    """Cross-source ticket. Source is recorded in ``source`` for traceability."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str  # source-native id, e.g. "PROJ-123" or "lin_abc123"
    source: Literal[
        "jira",
        "linear",
        "asana",
        "github_issue",
        "gitlab_issue",
        "ado_workitem",
        "productboard",
        "other",
    ] = "other"
    title: str
    summary: str | None = None
    status: TicketStatus = "open"
    priority: Literal["lowest", "low", "medium", "high", "highest", "critical"] | None = None
    assignee: str | None = None  # PersonAtom handle
    reporter: str | None = None
    labels: list[str] = Field(default_factory=list)
    components: list[str] = Field(default_factory=list)
    affected_repos: list[str] = Field(default_factory=list)
    affected_services: list[str] = Field(default_factory=list)
    epic_id: str | None = None  # EpicAtom.id
    sprint_id: str | None = None  # SprintAtom.id
    url: str | None = None
    parent_id: str | None = None  # for subtasks
    due_at: str | None = None  # ISO-8601


class TicketAtom(BaseAtom):
    type: Literal[AtomType.TICKET] = AtomType.TICKET
    payload: TicketPayload  # type: ignore[assignment]


class EpicPayload(BaseModel):
    """A multi-sprint umbrella over Tickets."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: str = "other"
    title: str
    summary: str | None = None
    status: TicketStatus = "open"
    owner: str | None = None
    ticket_ids: list[str] = Field(default_factory=list)
    roadmap_item_id: str | None = None
    url: str | None = None
    starts_at: str | None = None
    ends_at: str | None = None


class EpicAtom(BaseAtom):
    type: Literal[AtomType.EPIC] = AtomType.EPIC
    payload: EpicPayload  # type: ignore[assignment]


class SprintPayload(BaseModel):
    """An iteration. Tickets carry ``sprint_id`` referencing this atom."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: str = "other"
    name: str
    state: Literal["future", "active", "closed"] = "future"
    starts_at: str
    ends_at: str
    goal: str | None = None
    ticket_ids: list[str] = Field(default_factory=list)


class SprintAtom(BaseAtom):
    type: Literal[AtomType.SPRINT] = AtomType.SPRINT
    payload: SprintPayload  # type: ignore[assignment]


class OkrPayload(BaseModel):
    """OKR (objective + key result). Aligns Changes with strategic outcomes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: str = "other"
    period: str  # e.g. "2026Q1"
    objective: str
    key_result: str | None = None
    owner: str | None = None
    target_metric: str | None = None
    progress_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    linked_ticket_ids: list[str] = Field(default_factory=list)


class OkrAtom(BaseAtom):
    type: Literal[AtomType.OKR] = AtomType.OKR
    payload: OkrPayload  # type: ignore[assignment]


class RoadmapItemPayload(BaseModel):
    """A roadmap commitment that rolls up Tickets/Epics + customer commitments."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str
    source: str = "other"
    title: str
    summary: str | None = None
    quarter: str | None = None  # e.g. "2026Q2"
    status: Literal[
        "proposed", "planned", "in_progress", "shipped", "deferred", "cancelled"
    ] = "proposed"
    owner: str | None = None
    epic_ids: list[str] = Field(default_factory=list)
    commitment_ids: list[str] = Field(default_factory=list)
    url: str | None = None


class RoadmapItemAtom(BaseAtom):
    type: Literal[AtomType.ROADMAP_ITEM] = AtomType.ROADMAP_ITEM
    payload: RoadmapItemPayload  # type: ignore[assignment]


__all__ = [
    "EpicAtom",
    "EpicPayload",
    "OkrAtom",
    "OkrPayload",
    "RoadmapItemAtom",
    "RoadmapItemPayload",
    "SprintAtom",
    "SprintPayload",
    "TicketAtom",
    "TicketPayload",
    "TicketStatus",
]
