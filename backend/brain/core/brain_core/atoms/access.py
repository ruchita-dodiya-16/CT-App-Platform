"""Access / presence / identity atoms — AccessGrant / JitAccess /
PermissionRequest / LiveActivity / Presence / Expertise.

These fill the ``ownership`` slice of :class:`BrainContextBundle`. They
are produced by the platform's RBAC writes, the CloudTrail extractor,
and the IDE/MCP sidecar. ``LiveActivityAtom`` / ``PresenceAtom`` are
ephemeral (TTL configured on the topic — see ``topics.yaml``).
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class AccessGrantPayload(BaseModel):
    """A standing access grant (RBAC row, IAM role, repo permission)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    principal: str  # PersonAtom handle or service account
    principal_kind: Literal["user", "service_account", "team", "role"] = "user"
    resource_kind: Literal[
        "repo", "service", "data_store", "cloud_resource", "topic", "namespace", "other"
    ] = "repo"
    resource_id: str
    permission_level: Literal["read", "triage", "write", "maintain", "admin", "owner"] = (
        "read"
    )
    granted_by: str | None = None
    granted_at: str
    expires_at: str | None = None
    source: Literal[
        "platform_acl", "github", "gitlab", "ado", "aws_iam", "gcp_iam", "okta", "other"
    ] = "platform_acl"
    justification: str | None = None


class AccessGrantAtom(BaseAtom):
    type: Literal[AtomType.ACCESS_GRANT] = AtomType.ACCESS_GRANT
    payload: AccessGrantPayload  # type: ignore[assignment]


class JitAccessPayload(BaseModel):
    """A time-bounded just-in-time / break-glass elevation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    principal: str
    resource_kind: str
    resource_id: str
    elevated_role: str
    reason: str
    approved_by: str | None = None
    requested_at: str
    starts_at: str
    expires_at: str
    revoked_at: str | None = None
    source: Literal[
        "cloudtrail", "okta", "teleport", "internal", "pagerduty_iam", "other"
    ] = "cloudtrail"
    ticket_url: str | None = None


class JitAccessAtom(BaseAtom):
    type: Literal[AtomType.JIT_ACCESS] = AtomType.JIT_ACCESS
    payload: JitAccessPayload  # type: ignore[assignment]


class PermissionRequestPayload(BaseModel):
    """A request for additional access that is still pending or recently resolved."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    principal: str
    resource_kind: str
    resource_id: str
    requested_permission_level: str
    reason: str
    state: Literal["pending", "approved", "denied", "cancelled", "auto_expired"] = "pending"
    requested_at: str
    decided_at: str | None = None
    decided_by: str | None = None
    source: Literal["platform", "github", "slack", "manual", "other"] = "platform"


class PermissionRequestAtom(BaseAtom):
    type: Literal[AtomType.PERMISSION_REQUEST] = AtomType.PERMISSION_REQUEST
    payload: PermissionRequestPayload  # type: ignore[assignment]


class LiveActivityPayload(BaseModel):
    """A short-lived signal that someone is *actively* in a file/PR/incident.

    TTL is configured at the topic level (``atoms.live_activity`` → 30 min).
    The assembler / linker is responsible for pruning stale rows.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    actor: str  # PersonAtom handle
    surface: Literal["ide", "pr", "incident", "doc", "slack", "other"] = "ide"
    target_kind: Literal["file", "function", "repo", "pr", "incident", "doc"] = "file"
    target_id: str  # path / repo / pr_id / incident_id
    activity: Literal[
        "viewing", "editing", "reviewing", "commenting", "on_call", "debugging"
    ] = "editing"
    started_at: str
    expires_at: str
    metadata: dict[str, str] = Field(default_factory=dict)


class LiveActivityAtom(BaseAtom):
    type: Literal[AtomType.LIVE_ACTIVITY] = AtomType.LIVE_ACTIVITY
    payload: LiveActivityPayload  # type: ignore[assignment]


class PresencePayload(BaseModel):
    """Coarsest presence signal (online / away). Very short TTL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    actor: str
    state: Literal["online", "away", "dnd", "offline"] = "online"
    surface: Literal["slack", "ide", "platform", "other"] = "slack"
    last_seen_at: str
    status_text: str | None = None


class PresenceAtom(BaseAtom):
    type: Literal[AtomType.PRESENCE] = AtomType.PRESENCE
    payload: PresencePayload  # type: ignore[assignment]


class ExpertisePayload(BaseModel):
    """A derived signal of a person's expertise in a domain.

    Materialised nightly from PersonAtom.expertise_domains +
    DecisionAtom + DiscussionAtom density (see plan §4.4 expertise batch).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    person: str  # PersonAtom handle
    domain: str  # e.g. "auth.oauth", "infra.k8s", "billing.invoicing"
    score: float = Field(..., ge=0.0, le=1.0)
    signals: list[
        Literal[
            "file_authorship",
            "decision_density",
            "discussion_density",
            "review_count",
            "incident_oncall",
            "self_declared",
        ]
    ] = Field(default_factory=list)
    sample_size: int = 0
    derived_at: str
    summary: str | None = None


class ExpertiseAtom(BaseAtom):
    type: Literal[AtomType.EXPERTISE] = AtomType.EXPERTISE
    payload: ExpertisePayload  # type: ignore[assignment]


__all__ = [
    "AccessGrantAtom",
    "AccessGrantPayload",
    "ExpertiseAtom",
    "ExpertisePayload",
    "JitAccessAtom",
    "JitAccessPayload",
    "LiveActivityAtom",
    "LiveActivityPayload",
    "PermissionRequestAtom",
    "PermissionRequestPayload",
    "PresenceAtom",
    "PresencePayload",
]
