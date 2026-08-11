"""Business atoms — Customer / CustomerImpact / Commitment / BusinessMetric.

These fill the ``business`` slice of :class:`BrainContextBundle`. They are
populated by ``customer_extractor`` (Salesforce / HubSpot / Zendesk /
internal CRM) so PR-comment, Release Readiness, Compliance dashboard, and
Ask-the-Brain can reason about "who is impacted and what did we promise".
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_core.atoms.base import BaseAtom
from brain_core.atoms.types import AtomType


class CustomerPayload(BaseModel):
    """A customer account."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    external_id: str  # CRM-native id
    name: str
    source: Literal["salesforce", "hubspot", "zendesk", "stripe", "internal", "other"] = (
        "internal"
    )
    tier: Literal["free", "starter", "growth", "enterprise", "strategic"] | None = None
    arr_usd: float | None = Field(default=None, ge=0.0)
    segment: str | None = None
    region: str | None = None
    primary_contact: str | None = None  # PersonAtom handle
    health_score: float | None = Field(default=None, ge=0.0, le=100.0)
    industry: str | None = None
    url: str | None = None


class CustomerAtom(BaseAtom):
    type: Literal[AtomType.CUSTOMER] = AtomType.CUSTOMER
    payload: CustomerPayload  # type: ignore[assignment]


class CustomerImpactPayload(BaseModel):
    """An impact link between a Change/Incident/Release and a Customer."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    customer_id: str
    direction: Literal["positive", "negative", "neutral"] = "neutral"
    severity: Literal["low", "medium", "high", "critical"] = "medium"
    summary: str
    detected_at: str
    incident_id: str | None = None
    change_id_link: str | None = None  # explicit Change link (separate from BaseAtom.change_id)
    release_id: str | None = None
    estimated_arr_at_risk_usd: float | None = Field(default=None, ge=0.0)
    source: Literal[
        "manual", "support_ticket", "incident_review", "sla_breach", "other"
    ] = "manual"


class CustomerImpactAtom(BaseAtom):
    type: Literal[AtomType.CUSTOMER_IMPACT] = AtomType.CUSTOMER_IMPACT
    payload: CustomerImpactPayload  # type: ignore[assignment]


class CommitmentPayload(BaseModel):
    """A customer-facing commitment (SLA / contract / promise)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    customer_id: str | None = None
    title: str
    summary: str
    kind: Literal[
        "sla", "uptime", "feature_promise", "compliance", "data_residency", "support", "other"
    ] = "sla"
    target_metric: str | None = None
    target_value: str | None = None
    starts_at: str | None = None
    ends_at: str | None = None
    status: Literal["active", "at_risk", "breached", "fulfilled", "cancelled"] = "active"
    owner: str | None = None
    contract_url: str | None = None
    affected_services: list[str] = Field(default_factory=list)
    linked_ticket_ids: list[str] = Field(default_factory=list)


class CommitmentAtom(BaseAtom):
    type: Literal[AtomType.COMMITMENT] = AtomType.COMMITMENT
    payload: CommitmentPayload  # type: ignore[assignment]


class BusinessMetricPayload(BaseModel):
    """A scalar business KPI snapshot (ARR, MRR, NPS, etc.)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str  # e.g. "weekly_active_users", "MRR_usd"
    value: float
    unit: str | None = None
    period: str  # ISO date or YYYY-Wxx
    source: Literal[
        "salesforce", "stripe", "amplitude", "looker", "internal", "other"
    ] = "internal"
    direction: Literal["up", "down", "flat"] = "flat"
    target: float | None = None
    summary: str | None = None


class BusinessMetricAtom(BaseAtom):
    type: Literal[AtomType.BUSINESS_METRIC] = AtomType.BUSINESS_METRIC
    payload: BusinessMetricPayload  # type: ignore[assignment]


__all__ = [
    "BusinessMetricAtom",
    "BusinessMetricPayload",
    "CommitmentAtom",
    "CommitmentPayload",
    "CustomerAtom",
    "CustomerImpactAtom",
    "CustomerImpactPayload",
    "CustomerPayload",
]
