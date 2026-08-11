"""Pydantic schemas for the provenance API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class BrainProxyModel(BaseModel):
    """Preserve graph payload fields that Brain may add between platform releases."""

    model_config = ConfigDict(extra="allow")


# ── Provenance ──────────────────────────────────────────────────────


class OutcomeStrip(BrainProxyModel):
    """ChangeAtom → DeployAtom → ReleaseAtom → IncidentAtom outcome strip.

    Surfaces the "what happened after merge" lineage. ``status`` is one of:

    - ``empty``      – no outcome data yet
    - ``merged``     – tracked but not deployed
    - ``deployed``   – at least one DeployAtom recorded
    - ``released``   – tag / version published downstream
    - ``regressed``  – linked IncidentAtom or RollbackAtom present
    """

    deploys: list[dict[str, Any]] = Field(default_factory=list)
    releases: list[dict[str, Any]] = Field(default_factory=list)
    incidents: list[dict[str, Any]] = Field(default_factory=list)
    rollbacks: list[dict[str, Any]] = Field(default_factory=list)
    postmortems: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "empty"


class ProvenanceLineageResponse(BrainProxyModel):
    """Wraps the Brain API provenance response for a single change."""

    change_id: str
    org_id: int
    change: Optional[dict[str, Any]] = None
    author: Optional[str] = None
    author_decisions: list[dict[str, Any]] = Field(default_factory=list)
    merge_events: list[dict[str, Any]] = Field(default_factory=list)
    merged_by: Optional[str] = None
    merge_commit_sha: Optional[str] = None
    deployments: list[dict[str, Any]] = Field(default_factory=list)
    deployed_by: list[str] = Field(default_factory=list)
    chain_of_custody: Optional[dict[str, Any]] = None
    provenance_atoms: list[dict[str, Any]] = Field(default_factory=list)
    context_consumed: list[dict[str, Any]] = Field(default_factory=list)
    policies_applied: list[dict[str, Any]] = Field(default_factory=list)
    human_reviewers: list[dict[str, Any]] = Field(default_factory=list)
    triggered_by: list[dict[str, Any]] = Field(default_factory=list)
    context_atom_ids: list[str] = Field(default_factory=list)
    policy_ids_active: list[str] = Field(default_factory=list)
    precedent_change_ids: list[str] = Field(default_factory=list)
    outcome_strip: Optional[OutcomeStrip] = None
    explain_narrative: Optional[str] = None
    chain_hash: Optional[str] = None
    generated_at: Optional[datetime] = None


# ── Agent lineage ───────────────────────────────────────────────────


class AgentLineageResponse(BrainProxyModel):
    """Wraps the Brain API agent lineage response."""

    agent_id: str
    org_id: int
    since: str
    items: list[dict[str, Any]] = Field(default_factory=list)
    count: int = 0
    chain_hash: Optional[str] = None
    generated_at: Optional[datetime] = None


class AgentActionsResponse(BrainProxyModel):
    """Cross-agent provenance report from Brain."""

    items: list[dict[str, Any]] = Field(default_factory=list)
    count: int = 0
    since: Optional[str] = None
    chain_hash: Optional[str] = None
