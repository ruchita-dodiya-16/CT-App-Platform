from __future__ import annotations

import json
import time
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
from email.utils import format_datetime
from typing import Any, Literal

import structlog
from brain_assembler.strategies.readiness_explain import (
    ImprovementCodeFact,
    PRSExplainInput,
    ReasonCodeFact,
    TargetSurface,
    explain_prs,
)
from brain_assembler.strategies.readiness_preview import (
    ReadinessPreviewInput,
    _preview_cache_key,
)
from brain_assembler.strategies.readiness_preview import run as run_readiness_preview
from brain_core.atoms.readiness import (
    ReadinessBand,
    ReadinessContradiction,
    ReadinessPrecedent,
    ReadinessReason,
    ReadinessSnapshotPayload,
)
from fastapi import HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ulid import ULID

from brain_api.config import PRSFlags, get_settings, prs_flags
from brain_api.dependencies.auth import JWTClaims, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.graph_payload import wire_ready_record
from brain_api.logging_config import get_logger
from brain_api.metrics import (
    API_PRS_READ_PROJECT_LATENCY_MS,
    API_PRS_READ_PROJECT_TOTAL,
    API_PRS_READ_PROJECTION_LATENCY_MS,
    API_PRS_READ_PROJECTION_TOTAL,
    API_PRS_READ_TIMESERIES_LATENCY_MS,
    API_PRS_READ_TIMESERIES_TOTAL,
    API_PRS_READ_WEIGHTS_LATENCY_MS,
    API_PRS_READ_WEIGHTS_TOTAL,
    BRAIN_PRS_AGGREGATION_COMPUTE_LATENCY_MS,
    BRAIN_PRS_AGGREGATION_COMPUTE_TOTAL,
    BRAIN_PRS_PROJECTION_COMPUTE_LATENCY_MS,
    BRAIN_PRS_PROJECTION_COMPUTE_TOTAL,
    PRS_V1_DEPRECATED_CALLS_TOTAL,
    READINESS_PREVIEW_IDEMPOTENT_HITS_TOTAL,
)
from brain_api.neo4j_client import Neo4jClient
from brain_api.redis_client import RedisClient
from brain_api.redpanda_client import RedpandaProducer
from brain_api.services.project_prs import (
    ChangeSnapshotRow,
    ImpactInputs,
    ProjectPRSReceipt,
    compute_impact_weight,
    compute_project_prs,
)
from brain_api.services.projection import (
    GateRec,
    ProjectionInputs,
    ProjectionResult,
    compute_projection,
    derive_gate_recommendation,
)

_log = get_logger(__name__)
_deprecated_log = structlog.get_logger("brain_api.prs.deprecated")


def surface_authorized(claims: JWTClaims, target_surface: TargetSurface) -> bool:
    """Non-UI presentation surfaces require admin until a surface-scope JWT claim exists."""
    if target_surface == "ui":
        return True
    return claims.role in {"admin", "service", "system"}


class AgentInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["cursor", "claude_code", "antigravity", "custom", "human"] = "custom"
    version: str | None = None
    prompt_version: str | None = None
    human_in_the_loop: bool = False


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["code_edit", "shell_command", "pr_merge", "deploy", "policy_write", "custom"] = "code_edit"
    summary: str
    diff_unified: str | None = None
    files: list[str] = Field(default_factory=list)
    commands: list[str] = Field(default_factory=list)
    target_env: Literal["prod", "staging"] | None = None
    evidence: str | None = None


class ReadinessPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: AgentInfo
    proposed_action: ProposedAction


class PRSChangeReadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["readiness.v2"] = "readiness.v2"
    change_id: str
    org_id: int
    score: int = Field(ge=0, le=100)
    score_unit: float = Field(ge=0.0, le=1.0)
    band: ReadinessBand
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: GateRec
    weights_version: str
    components: dict[str, float]
    weights: dict[str, float]
    sample_sizes: dict[str, int]
    freshness: dict[str, float]
    presence: dict[str, bool]
    missing_signals: list[str] = Field(default_factory=list)
    reasons: list[ReadinessReason]
    contradictions: list[ReadinessContradiction]
    precedents: list[ReadinessPrecedent] = Field(default_factory=list)
    narrative: str | None = None
    degraded: bool
    degraded_reason: str | None = None
    compute_latency_ms: int = 0
    computed_at: datetime
    snapshot_atom_id: str | None
    triggering_atom_id: str | None = None
    triggering_event_kind: str | None = None
    project_id: str | None = None
    repo_full_name: str | None = None
    pr_number: int | None = None
    change_status: Literal["intent", "open", "merged", "closed", "rolled_back"] = "intent"
    service_criticality: str | None = None
    impact_weight: float = Field(ge=0.0)
    is_policy_blocked: bool = False
    evidence_completeness: float = Field(ge=0.0, le=1.0)


class PRSChangeHistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_atom_id: str
    computed_at: datetime
    score: int
    band: ReadinessBand
    confidence: float
    weights_version: str
    triggering_atom_id: str | None
    degraded: bool
    impact_weight: float = Field(ge=0.0)
    change_status: Literal["intent", "open", "merged", "closed", "rolled_back"] = "intent"


class PRSChangeHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str
    items: list[PRSChangeHistoryItem]
    next_cursor: datetime | None


class PRSExplainResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str
    org_id: int
    score: int = Field(ge=0, le=100)
    band: Literal["ready", "warn", "blocked"]
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: GateRec
    headline: str | None = None
    summary_paragraph: str | None = None
    top_drivers_human: list[str] = Field(default_factory=list, max_length=3)
    improvement_actions_human: list[str] = Field(default_factory=list, max_length=3)
    gate_rationale_human: str | None = None
    evidence_completeness_human: str | None = None
    cited_reason_codes: list[str] = Field(default_factory=list)
    cited_improvement_codes: list[str] = Field(default_factory=list)
    degraded: bool = False


class PRSChangeListItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str
    project_id: str | None = None
    repo_full_name: str | None = None
    pr_number: int | None = None
    branch: str | None = None
    score: int
    band: Literal["ready", "warn", "blocked"]
    confidence: float
    gate_recommendation: GateRec
    impact_weight: float
    change_status: Literal["intent", "open", "merged", "closed", "rolled_back"]
    computed_at: datetime


class PRSChangeListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[PRSChangeListItem]
    next_cursor: str | None
    count: int


class PRSProjectReadinessResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    org_id: int
    window: Literal["7d", "14d", "30d"]
    project_score: float
    open_pr_exposure: float
    worst_if_merged: float
    band_distribution: dict[Literal["ready", "warn", "blocked"], int]
    gate_recommendation_distribution: dict[GateRec, int]
    receipt: ProjectPRSReceipt
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSProjectTimeseriesItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket: str
    project_score: float
    open_pr_exposure: float
    mean_confidence: float
    n_changes: int


class PRSProjectTimeseriesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    view: Literal["sprint", "week", "day"]
    items: list[PRSProjectTimeseriesItem]
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSProjectOpenChangeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    change_id: str
    snapshot_atom_id: str | None = None
    pr_number: int | None = None
    branch: str | None = None
    change_score: int
    band: Literal["ready", "warn", "blocked"]
    impact_weight: float
    projected_project_score: float
    gate_recommendation: GateRec
    top_driver_codes: list[str] = Field(default_factory=list)
    improvement_codes: list[str] = Field(default_factory=list)
    change_status: Literal["open", "merged", "all", "intent", "closed", "rolled_back"]
    last_event_at: datetime


class PRSProjectOpenChangesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str
    items: list[PRSProjectOpenChangeItem]
    next_cursor: str | None
    count: int
    status: Literal["ok", "awaiting_data"] = "ok"
    awaiting_data: bool = False
    message: str | None = None


class PRSProjectionResponse(ProjectionResult):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PRSRecomputeAck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    accepted: bool
    debounce_remaining_s: int


class ReadinessTimeseriesItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sprint_id: str | None = None
    sprint_start: date | None = None
    sprint_end: date | None = None
    release_window_id: str | None = None
    service_id: str | None = None
    agent_kind: str | None = None
    n_changes: int
    mean_score: float
    p50_score: float | None = None
    p90_score: float | None = None
    p10_score: float | None = None
    pct_ready: float
    pct_warn: float
    pct_blocked: float
    mean_confidence: float
    n_incidents_post_merge: int | None = None
    n_rollbacks_post_merge: int | None = None


class ReadinessTimeseriesResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: Literal["sprint", "release_window", "service", "agent_kind", "team"]
    items: list[ReadinessTimeseriesItem]


class ReadinessWeightsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int
    version: str
    weights: dict[str, float]
    thresholds: dict[str, Any]
    fit_at: datetime
    n_samples: int
    fit_metrics: dict[str, Any]


def _observe(counter: Any, hist: Any, *, org_id: int, status_value: str, started: float) -> None:
    counter.labels(str(org_id), status_value).inc()
    hist.labels(str(org_id), status_value).observe((time.perf_counter() - started) * 1000.0)


def _window_bounds(window: Literal["7d", "14d", "30d"]) -> tuple[datetime, datetime]:
    end = datetime.now(UTC)
    days = {"7d": 7, "14d": 14, "30d": 30}[window]
    return end - timedelta(days=days), end


def _coerce_json(value: Any, fallback: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return fallback
    return value if value is not None else fallback


def _as_change_snapshot_row(row: dict[str, Any]) -> ChangeSnapshotRow:
    return ChangeSnapshotRow(
        change_id=str(row["change_id"]),
        score=int(row["score"]),
        score_unit=float(row.get("score_unit") or (int(row["score"]) / 100.0)),
        band=str(row["band"]),
        confidence=float(row["confidence"]),
        impact_weight=float(row.get("impact_weight") or 1.0),
        evidence_completeness=float(row.get("evidence_completeness") or 0.0),
        change_status=str(row.get("change_status") or "intent"),
        is_policy_blocked=bool(row.get("is_policy_blocked") or False),
    )


def _reasons_to_driver_facts(reasons: Sequence[ReadinessReason]) -> list[ReasonCodeFact]:
    reason_component_map = {
        "agent_low_track_record": "agent_track",
        "service_high_blast_radius": "service_crit",
        "human_review_coverage_low": "human_review",
        "repeated_antipattern_detected": "antipattern",
        "rollback_history_in_window": "rollback",
        "policy_violation": "plan_check",
        "introduces_known_risk": "risk",
        "kev_match": "risk",
        "ci_failed_overriding_priors": "ci",
        "ci_missing_for_change": "ci",
        "ci_not_configured": "ci",
        "service_criticality_missing": "service_crit",
        "novel_change_low_precedent_evidence": "precedent",
        "novel_org_priors_in_use": "precedent",
        "massive_refactor_blast_radius": "service_crit",
        "infra_only_pr": "service_crit",
        "tier0_autonomous_block": "service_crit",
        "low_confidence_blocked": "risk",
        "contradiction_detected": "risk",
        "ai_generated_no_track_record": "agent_track",
        "ci_pass_rate_high": "ci",
        "precedent_clean_high": "precedent",
        "policy_pass_high": "plan_check",
        "human_review_complete": "human_review",
        "agent_track_record_high": "agent_track",
        "hotfix_override_warn": "risk",
    }
    return [
        ReasonCodeFact(
            code=reason.code,
            severity=reason.severity,
            component=reason_component_map.get(reason.code, "risk"),
            placeholder_subject=None,
        )
        for reason in reasons[:10]
    ]


def _improvement_facts(response: PRSChangeReadResponse) -> list[ImprovementCodeFact]:
    improvements = [ImprovementCodeFact(code=code, placeholder_subject=None) for code in response.missing_signals[:10]]
    if improvements:
        return improvements
    return [
        ImprovementCodeFact(code=f"address_{reason.code}", placeholder_subject=None)
        for reason in response.reasons[:3]
    ]


def _derive_gate_recommendation(
    response: PRSChangeReadResponse,
    *,
    has_tier0_autonomous: bool = False,
    has_kev_critical: bool = False,
) -> GateRec:
    candidate = ChangeSnapshotRow(
        change_id=response.change_id,
        score=response.score,
        score_unit=response.score_unit,
        band=str(response.band),
        confidence=response.confidence,
        impact_weight=response.impact_weight,
        evidence_completeness=response.evidence_completeness,
        change_status=response.change_status,
        is_policy_blocked=response.is_policy_blocked,
    )
    inputs = ProjectionInputs(
        project_rows=[candidate],
        candidate=candidate,
        candidate_reasons=response.reasons,
        candidate_band=str(response.band),
        candidate_confidence=response.confidence,
        has_critical_risk=any(reason.severity == "critical" for reason in response.reasons),
        has_kev_critical=has_kev_critical,
        has_tier0_autonomous=has_tier0_autonomous,
        missing_critical_evidence=bool(response.missing_signals) or response.evidence_completeness < 1.0,
    )
    return derive_gate_recommendation(inputs)


def _gate_from_snapshot_row(
    row: dict[str, Any],
    *,
    has_tier0_autonomous: bool = False,
    has_kev_critical: bool = False,
) -> GateRec:
    """Derive the deterministic gate recommendation directly from a readiness_timeseries row.

    Used by the listing / project rollup paths that lack populated reasons/missing_signals;
    semantics match `_derive_gate_recommendation` with empty reasons and empty missing_signals.
    """
    candidate = _as_change_snapshot_row(row)
    inputs = ProjectionInputs(
        project_rows=[candidate],
        candidate=candidate,
        candidate_reasons=[],
        candidate_band=candidate.band,
        candidate_confidence=candidate.confidence,
        has_critical_risk=False,
        has_kev_critical=has_kev_critical,
        has_tier0_autonomous=has_tier0_autonomous,
        missing_critical_evidence=candidate.evidence_completeness < 1.0,
    )
    return derive_gate_recommendation(inputs)


async def _get_change(neo_client: Neo4jClient, *, org_id: int, change_id: str) -> dict[str, Any]:
    rows = await neo_client.run_read(
        """
        MATCH (c:Atom {id: $cid, type: 'change'})
        WHERE c.org_id = $org_id
        RETURN c {.*} AS change
        LIMIT 1
        """,
        {"cid": change_id, "org_id": org_id},
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "change not found")
    return wire_ready_record(rows[0]["change"])


async def _get_latest_payload(neo_client: Neo4jClient, *, org_id: int, change_id: str) -> ReadinessSnapshotPayload:
    rows = await neo_client.run_read(
        """
        MATCH (n:Atom {change_id: $cid, type: 'readiness_snapshot'})
        WHERE n.org_id = $org_id
        RETURN n {.*} AS atom
        ORDER BY n.event_time DESC
        LIMIT 1
        """,
        {"org_id": org_id, "cid": change_id},
    )
    if not rows:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "readiness snapshot not found")
    atom = wire_ready_record(rows[0]["atom"])
    payload = atom.get("payload") or {}
    if payload.get("schema_version") != "readiness.v2":
        payload = {**payload, "schema_version": "readiness.v2"}
    return ReadinessSnapshotPayload.model_validate(payload)


async def _rate_limit(redis_dep: RedisClient, key: str, *, per_min: int) -> None:
    bucket = f"{key}:{int(time.time() // 60)}"
    count = await redis_dep.client.incr(redis_dep._ns(bucket))  # noqa: SLF001
    if count == 1:
        await redis_dep.client.expire(redis_dep._ns(bucket), 70)  # noqa: SLF001
    if count > per_min:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "rate limit exceeded")


async def _fetch_latest_timeseries_metadata(org_id: int, change_id: str) -> dict[str, Any]:
    aw = await audit_writer()
    row = await aw.pool.fetchrow(
        """
        SELECT project_id, repo_full_name, pr_number, change_status, service_criticality,
               impact_weight, is_policy_blocked, evidence_completeness
        FROM readiness_timeseries
        WHERE org_id = $1 AND change_id = $2
        ORDER BY computed_at DESC
        LIMIT 1
        """,
        org_id,
        change_id,
    )
    return dict(row) if row else {}


def _response_from_payload(
    *,
    change_id: str,
    org_id: int,
    payload: ReadinessSnapshotPayload,
    metadata: dict[str, Any],
) -> PRSChangeReadResponse:
    response = PRSChangeReadResponse(
        change_id=change_id,
        org_id=org_id,
        score=payload.score,
        score_unit=payload.score_unit,
        band=payload.band,
        confidence=payload.confidence,
        gate_recommendation="NEEDS_REVIEW",
        weights_version=payload.weights_version,
        components=payload.components,
        weights=payload.weights,
        sample_sizes=payload.sample_sizes,
        freshness=payload.freshness,
        presence=payload.presence,
        missing_signals=payload.missing_signals,
        reasons=payload.reasons,
        contradictions=payload.contradictions,
        precedents=payload.precedents,
        narrative=payload.narrative,
        degraded=payload.degraded,
        degraded_reason=payload.degraded_reason,
        compute_latency_ms=payload.compute_latency_ms,
        computed_at=payload.computed_at,
        snapshot_atom_id=payload.snapshot_atom_id,
        triggering_atom_id=payload.triggering_atom_id,
        triggering_event_kind=payload.triggering_event_kind,
        project_id=str(metadata.get("project_id")) if metadata.get("project_id") is not None else None,
        repo_full_name=metadata.get("repo_full_name"),
        pr_number=int(metadata["pr_number"]) if metadata.get("pr_number") is not None else None,
        change_status=str(metadata.get("change_status") or "intent"),
        service_criticality=metadata.get("service_criticality"),
        impact_weight=float(metadata.get("impact_weight") or 1.0),
        is_policy_blocked=bool(metadata.get("is_policy_blocked") or False),
        evidence_completeness=float(metadata.get("evidence_completeness") or 0.0),
    )
    return response.model_copy(update={"gate_recommendation": _derive_gate_recommendation(response)})


async def get_change_readiness_service(
    *,
    change_id: str,
    claims: JWTClaims,
    neo_dep: Neo4jClient,
    redis_dep: RedisClient,
) -> PRSChangeReadResponse:
    org_id = require_org_access(claims, claims.org_id)
    await _rate_limit(redis_dep, f"readiness_read:{org_id}:{claims.sub}", per_min=600)
    cache_key = f"readiness:{org_id}:{change_id}"
    cached = await redis_dep.get_json(cache_key)
    if cached is not None:
        try:
            return PRSChangeReadResponse.model_validate(cached)
        except ValidationError:
            pass
    payload = await _get_latest_payload(neo_dep, org_id=org_id, change_id=change_id)
    metadata = await _fetch_latest_timeseries_metadata(org_id, change_id)
    response = _response_from_payload(change_id=change_id, org_id=org_id, payload=payload, metadata=metadata)
    await redis_dep.set_json(cache_key, response.model_dump(mode="json"), ttl_s=get_settings().BRAIN_READINESS_CACHE_TTL_S)
    return response


async def get_change_history_service(
    *,
    change_id: str,
    claims: JWTClaims,
    neo_dep: Neo4jClient,
    limit: int,
    before: datetime | None,
) -> PRSChangeHistoryResponse:
    org_id = require_org_access(claims, claims.org_id)
    await _get_change(neo_dep, org_id=org_id, change_id=change_id)
    aw = await audit_writer()
    rows = await aw.pool.fetch(
        """
        SELECT snapshot_atom_id, computed_at, score, band, confidence, weights_version,
               triggering_atom_id, degraded, impact_weight, change_status
        FROM readiness_timeseries
        WHERE org_id = $1 AND change_id = $2
          AND ($3::timestamptz IS NULL OR computed_at < $3)
        ORDER BY computed_at DESC
        LIMIT $4
        """,
        org_id,
        change_id,
        before,
        limit,
    )
    items = [PRSChangeHistoryItem.model_validate(dict(row)) for row in rows]
    return PRSChangeHistoryResponse(
        change_id=change_id,
        items=items,
        next_cursor=items[-1].computed_at if len(items) == limit else None,
    )


class _PreviewNeoAdapter:
    def __init__(self, client: Neo4jClient) -> None:
        self._client = client

    async def read(self, cypher: str, params: dict[str, Any]) -> list[dict[str, Any]]:
        return await self._client.run_read(cypher, params, require_org_filter=False)


class _PreviewRedisAdapter:
    def __init__(self, client: RedisClient) -> None:
        self.client = client.client


async def post_change_preview_service(
    *,
    change_id: str,
    body: ReadinessPreviewRequest,
    claims: JWTClaims,
    neo_dep: Neo4jClient,
    redis_dep: RedisClient,
    now_fn: Callable[[], datetime],
) -> PRSChangeReadResponse:
    org_id = require_org_access(claims, claims.org_id)
    await _get_change(neo_dep, org_id=org_id, change_id=change_id)
    await _rate_limit(redis_dep, f"readiness_preview:{org_id}:{body.agent.id}", per_min=30)
    preview_input = ReadinessPreviewInput(
        org_id=org_id,
        change_id=change_id,
        agent=body.agent.model_dump(mode="json"),
        proposed_action=body.proposed_action.model_dump(mode="json"),
        idempotency_key=None,
    )
    preview_key = f"readiness_preview:{org_id}:{change_id}:{_preview_cache_key(preview_input)}"
    if await redis_dep.client.get(preview_key):
        READINESS_PREVIEW_IDEMPOTENT_HITS_TOTAL.labels(str(org_id)).inc()
    payload = await run_readiness_preview(
        preview_input,
        neo_client=_PreviewNeoAdapter(neo_dep),
        redis_client=_PreviewRedisAdapter(redis_dep),
        now_fn=now_fn,
        timeout_ms=get_settings().BRAIN_READINESS_PREVIEW_BUDGET_MS,
    )
    metadata = await _fetch_latest_timeseries_metadata(org_id, change_id)
    return _response_from_payload(change_id=change_id, org_id=org_id, payload=payload, metadata=metadata)


async def build_explain_response(
    *,
    change_response: PRSChangeReadResponse,
    target_surface: TargetSurface,
    flags: PRSFlags | None = None,
) -> PRSExplainResponse:
    """Render a PRSExplainResponse from an already-resolved change readiness.

    Callers that already hold a PRSChangeReadResponse (e.g. the broker) use this
    helper to avoid re-fetching the readiness payload. Auth checks are the
    caller's responsibility; this helper performs neither surface authorization
    nor org enforcement.
    """
    flags = flags or prs_flags()
    explain = await explain_prs(
        PRSExplainInput(
            org_id=change_response.org_id,
            change_id=change_response.change_id,
            project_id=change_response.project_id,
            band=str(change_response.band),
            score=change_response.score,
            confidence=change_response.confidence,
            gate_recommendation=change_response.gate_recommendation,
            drivers=_reasons_to_driver_facts(change_response.reasons),
            improvements=_improvement_facts(change_response),
            if_merged=None,
            evidence_completeness=change_response.evidence_completeness,
            target_surface=target_surface,
            length_budget_chars=2000,
        ),
        flags=flags,
    )
    return PRSExplainResponse(
        change_id=change_response.change_id,
        org_id=change_response.org_id,
        score=change_response.score,
        band=str(change_response.band),
        confidence=change_response.confidence,
        gate_recommendation=change_response.gate_recommendation,
        headline=explain.headline,
        summary_paragraph=explain.summary_paragraph,
        top_drivers_human=explain.top_drivers_human[:3],
        improvement_actions_human=explain.improvement_actions_human[:3],
        gate_rationale_human=explain.gate_rationale_human,
        evidence_completeness_human=explain.evidence_completeness_human,
        cited_reason_codes=explain.cited_reason_codes,
        cited_improvement_codes=explain.cited_improvement_codes,
        degraded=explain.degraded,
    )


async def get_change_explain_service(
    *,
    change_id: str,
    claims: JWTClaims,
    target_surface: TargetSurface,
    neo_dep: Neo4jClient,
    redis_dep: RedisClient,
    flags: PRSFlags | None = None,
) -> PRSExplainResponse:
    if not surface_authorized(claims, target_surface):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "surface not authorized")
    flags = flags or prs_flags()
    change_response = await get_change_readiness_service(
        change_id=change_id, claims=claims, neo_dep=neo_dep, redis_dep=redis_dep
    )
    return await build_explain_response(
        change_response=change_response,
        target_surface=target_surface,
        flags=flags,
    )


async def post_change_recompute_service(
    *,
    change_id: str,
    claims: JWTClaims,
    redis_dep: RedisClient,
    producer_dep: RedpandaProducer,
    now_fn: Callable[[], datetime],
) -> PRSRecomputeAck:
    org_id = require_org_access(claims, claims.org_id)
    await _rate_limit(redis_dep, f"readiness_recompute:{org_id}", per_min=10)
    request_id = str(ULID())
    debounce_key = f"readiness:debounce:{org_id}:{change_id}"
    accepted = bool(
        await redis_dep.client.set(
            redis_dep._ns(debounce_key),  # noqa: SLF001
            request_id,
            nx=True,
            ex=get_settings().BRAIN_READINESS_RECOMPUTE_DEBOUNCE_S,
        )
    )
    if accepted:
        await producer_dep.emit(
            topic="atoms.readiness_snapshot.recompute_request",
            payload={
                "change_id": change_id,
                "org_id": org_id,
                "request_id": request_id,
                "requested_at": now_fn().isoformat(),
            },
            key=org_id,
        )
    ttl = await redis_dep.client.ttl(redis_dep._ns(debounce_key))  # noqa: SLF001
    return PRSRecomputeAck(request_id=request_id, accepted=accepted, debounce_remaining_s=max(int(ttl or 0), 0))


async def list_changes_service(
    *,
    claims: JWTClaims,
    project_id: str | None,
    status_filter: Literal["intent", "open", "merged", "closed", "rolled_back"] | None,
    band: Literal["ready", "warn", "blocked"] | None,
    limit: int,
    cursor: str | None,
) -> PRSChangeListResponse:
    org_id = require_org_access(claims, claims.org_id)
    aw = await audit_writer()
    # Apply only org+project filters inside the latest-snapshot CTE so DISTINCT
    # ON returns the *most recent* row per change. status_filter / band filters
    # then run on that latest row — otherwise an older row matching the filter
    # would surface even after the change's latest snapshot moved past it.
    inner_filters = ["org_id = $1"]
    args: list[Any] = [org_id]
    if project_id is not None:
        inner_filters.append(f"project_id = ${len(args) + 1}")
        args.append(project_id)
    outer_filters: list[str] = []
    if status_filter is not None:
        outer_filters.append(f"change_status = ${len(args) + 1}")
        args.append(status_filter)
    if band is not None:
        outer_filters.append(f"band = ${len(args) + 1}")
        args.append(band)
    if cursor is not None:
        outer_filters.append(f"change_id < ${len(args) + 1}")
        args.append(cursor)
    args.append(limit)
    outer_where = (" WHERE " + " AND ".join(outer_filters)) if outer_filters else ""
    rows = await aw.pool.fetch(
        f"""
        WITH latest AS (
            SELECT DISTINCT ON (change_id) *
            FROM readiness_timeseries
            WHERE {" AND ".join(inner_filters)}
            ORDER BY change_id, computed_at DESC
        )
        SELECT change_id, project_id, repo_full_name, pr_number, NULL::text AS branch, score, band, confidence,
               impact_weight, change_status, computed_at
        FROM latest
        {outer_where}
        ORDER BY change_id DESC
        LIMIT ${len(args)}
        """,
        *args,
    )
    items = [
        PRSChangeListItem(
            change_id=str(row["change_id"]),
            project_id=str(row["project_id"]) if row["project_id"] is not None else None,
            repo_full_name=row["repo_full_name"],
            pr_number=row["pr_number"],
            branch=row.get("branch"),
            score=row["score"],
            band=row["band"],
            confidence=float(row["confidence"]),
            gate_recommendation=_gate_from_snapshot_row(row),
            impact_weight=float(row["impact_weight"] or 1.0),
            change_status=row["change_status"],
            computed_at=row["computed_at"],
        )
        for row in rows
    ]
    next_cursor = items[-1].change_id if len(items) == limit else None
    return PRSChangeListResponse(items=items, next_cursor=next_cursor, count=len(items))


async def _load_project_rows(*, org_id: int, project_id: str, window: Literal["7d", "14d", "30d"]) -> list[dict[str, Any]]:
    window_start, window_end = _window_bounds(window)
    aw = await audit_writer()
    rows = await aw.pool.fetch(
        """
        WITH latest AS (
            SELECT DISTINCT ON (change_id) *
            FROM readiness_timeseries
            WHERE org_id = $1
              AND project_id = $2
              AND computed_at >= $3
              AND computed_at <= $4
            ORDER BY change_id, computed_at DESC
        )
        SELECT *
        FROM latest
        ORDER BY computed_at DESC
        """,
        org_id,
        project_id,
        window_start,
        window_end,
    )
    return [dict(row) for row in rows]


async def get_project_readiness_service(
    *,
    project_id: str,
    claims: JWTClaims,
    window: Literal["7d", "14d", "30d"],
) -> PRSProjectReadinessResponse:
    started = time.perf_counter()
    org_id = require_org_access(claims, claims.org_id)
    rows = await _load_project_rows(org_id=org_id, project_id=project_id, window=window)
    if not rows:
        window_start, window_end = _window_bounds(window)
        receipt = ProjectPRSReceipt(
            project_id=project_id,
            org_id=org_id,
            window_start=window_start,
            window_end=window_end,
            n_changes=0,
            weights_version="prs_v2",
            weighting_basis="service_criticality+blast_radius+policy_block",
            evidence_completeness_mean=0.0,
        )
        _observe(API_PRS_READ_PROJECT_TOTAL, API_PRS_READ_PROJECT_LATENCY_MS, org_id=org_id, status_value="awaiting_data", started=started)
        return PRSProjectReadinessResponse(
            project_id=project_id,
            org_id=org_id,
            window=window,
            project_score=0.0,
            open_pr_exposure=0.0,
            worst_if_merged=0.0,
            band_distribution={"ready": 0, "warn": 0, "blocked": 0},
            gate_recommendation_distribution={"READY": 0, "NEEDS_REVIEW": 0, "NOT_READY": 0},
            receipt=receipt,
            status="awaiting_data",
            awaiting_data=True,
            message="Readiness data is not available for this project yet.",
        )
    snapshot_rows = [_as_change_snapshot_row(row) for row in rows]
    window_start, window_end = _window_bounds(window)
    receipt = ProjectPRSReceipt(
        project_id=project_id,
        org_id=org_id,
        window_start=window_start,
        window_end=window_end,
        n_changes=0,
        weights_version=str(rows[0].get("weights_version") or "prs_v2"),
        weighting_basis="service_criticality+blast_radius+policy_block",
        evidence_completeness_mean=0.0,
    )
    project_result = compute_project_prs(rows=snapshot_rows, receipt_meta=receipt)
    band_distribution: dict[Literal["ready", "warn", "blocked"], int] = {"ready": 0, "warn": 0, "blocked": 0}
    gate_distribution: dict[GateRec, int] = {"READY": 0, "NEEDS_REVIEW": 0, "NOT_READY": 0}
    projected_scores: list[float] = []
    for index, row in enumerate(rows):
        band_distribution[str(row["band"])] += 1
        gate = _gate_from_snapshot_row(row)
        gate_distribution[gate] += 1
        candidate = snapshot_rows[index]
        projection = compute_projection(
            ProjectionInputs(
                project_rows=[item for pos, item in enumerate(snapshot_rows) if pos != index],
                candidate=candidate,
                candidate_reasons=[],
                candidate_band=candidate.band,
                candidate_confidence=candidate.confidence,
                has_critical_risk=False,
                has_kev_critical=False,
                has_tier0_autonomous=False,
                missing_critical_evidence=candidate.evidence_completeness < 1.0,
            )
        )
        projected_scores.append(projection.project_score_if_merged)
    _observe(API_PRS_READ_PROJECT_TOTAL, API_PRS_READ_PROJECT_LATENCY_MS, org_id=org_id, status_value="ok", started=started)
    BRAIN_PRS_AGGREGATION_COMPUTE_TOTAL.labels(str(org_id), "ok").inc()
    BRAIN_PRS_AGGREGATION_COMPUTE_LATENCY_MS.labels(str(org_id), "ok").observe((time.perf_counter() - started) * 1000.0)
    return PRSProjectReadinessResponse(
        project_id=project_id,
        org_id=org_id,
        window=window,
        project_score=project_result.project_score,
        open_pr_exposure=project_result.open_pr_exposure,
        worst_if_merged=min(projected_scores) if projected_scores else project_result.project_score,
        band_distribution=band_distribution,
        gate_recommendation_distribution=gate_distribution,
        receipt=project_result.receipt,
    )


async def get_project_timeseries_service(
    *,
    project_id: str,
    claims: JWTClaims,
    view: Literal["sprint", "week", "day"],
    from_: date,
    to: date,
) -> PRSProjectTimeseriesResponse:
    started = time.perf_counter()
    org_id = require_org_access(claims, claims.org_id)
    aw = await audit_writer()
    rows = await aw.pool.fetch(
        """
        SELECT change_id, score, band, confidence, impact_weight, change_status, computed_at,
               COALESCE(sprint_id, to_char(date_trunc('week', computed_at), 'IYYY-"W"IW')) AS sprint_bucket,
               to_char(date_trunc('week', computed_at), 'YYYY-MM-DD') AS week_bucket,
               to_char(date_trunc('day', computed_at), 'YYYY-MM-DD') AS day_bucket
        FROM readiness_timeseries
        WHERE org_id = $1
          AND project_id = $2
          AND computed_at::date >= $3
          AND computed_at::date <= $4
        ORDER BY computed_at DESC
        """,
        org_id,
        project_id,
        from_,
        to,
    )
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if view == "sprint":
            bucket = row["sprint_bucket"]
        elif view == "week":
            bucket = row["week_bucket"]
        else:
            bucket = row["day_bucket"]
        buckets[str(bucket)].append(dict(row))
    items: list[PRSProjectTimeseriesItem] = []
    for bucket, bucket_rows in sorted(buckets.items()):
        latest_by_change: dict[str, dict[str, Any]] = {}
        for row in bucket_rows:
            latest_by_change.setdefault(str(row["change_id"]), row)
        snapshot_rows = [_as_change_snapshot_row(row) for row in latest_by_change.values()]
        if not snapshot_rows:
            continue
        receipt = ProjectPRSReceipt(
            project_id=project_id,
            org_id=org_id,
            window_start=datetime.combine(from_, datetime.min.time(), tzinfo=UTC),
            window_end=datetime.combine(to, datetime.max.time(), tzinfo=UTC),
            n_changes=0,
            weights_version="prs_v2",
            weighting_basis="service_criticality+blast_radius+policy_block",
            evidence_completeness_mean=0.0,
        )
        project_result = compute_project_prs(rows=snapshot_rows, receipt_meta=receipt)
        items.append(
            PRSProjectTimeseriesItem(
                bucket=bucket,
                project_score=project_result.project_score,
                open_pr_exposure=project_result.open_pr_exposure,
                mean_confidence=sum(row.confidence for row in snapshot_rows) / len(snapshot_rows),
                n_changes=len(snapshot_rows),
            )
        )
    _observe(API_PRS_READ_TIMESERIES_TOTAL, API_PRS_READ_TIMESERIES_LATENCY_MS, org_id=org_id, status_value="ok", started=started)
    return PRSProjectTimeseriesResponse(
        project_id=project_id,
        view=view,
        items=items,
        status="ok" if items else "awaiting_data",
        awaiting_data=not bool(items),
        message=None if items else "Readiness timeseries data is not available for this project yet.",
    )


async def _fetch_payloads_and_changes_for_ids(
    neo_client: Neo4jClient,
    *,
    org_id: int,
    change_ids: list[str],
) -> dict[str, dict[str, Any]]:
    """Batched companion to `_get_latest_payload` + `_get_change`.

    The per-row variant cost up to 2N Neo4j round-trips for a 200-row page.
    This collapses that to one Cypher call returning a (latest_snapshot,
    change_atom) pair per change_id.
    """
    if not change_ids:
        return {}
    rows = await neo_client.run_read(
        """
        UNWIND $cids AS cid
        OPTIONAL MATCH (c:Atom {id: cid, type: 'change'})
        WHERE c.org_id = $org_id
        OPTIONAL MATCH (n:Atom {change_id: cid, type: 'readiness_snapshot'})
        WHERE n.org_id = $org_id
        WITH cid, c, n
        ORDER BY n.event_time DESC
        WITH cid, c, head(collect(n)) AS latest_snapshot
        RETURN cid AS change_id,
               c {.*} AS change,
               latest_snapshot {.*} AS atom
        """,
        {"cids": change_ids, "org_id": org_id},
    )
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        cid = str(row["change_id"])
        change = row.get("change")
        atom = row.get("atom")
        out[cid] = {
            "change": wire_ready_record(change) if change else None,
            "atom": wire_ready_record(atom) if atom else None,
        }
    return out


def _payload_from_atom(atom: dict[str, Any] | None) -> ReadinessSnapshotPayload | None:
    if not atom:
        return None
    payload = atom.get("payload") or {}
    if payload.get("schema_version") != "readiness.v2":
        payload = {**payload, "schema_version": "readiness.v2"}
    try:
        return ReadinessSnapshotPayload.model_validate(payload)
    except Exception:
        return None


def _project_change_item_from_prefetch(
    *,
    org_id: int,  # noqa: ARG001 — kept for symmetry with the sql-fetch caller
    project_snapshot_rows: list[ChangeSnapshotRow],
    row: dict[str, Any],
    payload: ReadinessSnapshotPayload | None,
    change: dict[str, Any] | None,
) -> PRSProjectOpenChangeItem:
    candidate = _as_change_snapshot_row(row)
    others = [item for item in project_snapshot_rows if item.change_id != candidate.change_id]
    change_payload = (change or {}).get("payload") or {}
    if payload is None:
        # Snapshot atom missing in Neo4j — fall back to the timeseries row so
        # the page still renders. Reasons/missing_signals are unavailable;
        # gate downgrades to NEEDS_REVIEW via the deterministic table.
        reasons: list[ReadinessReason] = []
        missing_signals: list[str] = []
    else:
        reasons = list(payload.reasons)
        missing_signals = list(payload.missing_signals)
    projection = compute_projection(
        ProjectionInputs(
            project_rows=others,
            candidate=candidate,
            candidate_reasons=reasons,
            candidate_band=candidate.band,
            candidate_confidence=candidate.confidence,
            has_critical_risk=any(reason.severity == "critical" for reason in reasons),
            has_kev_critical=False,
            has_tier0_autonomous=str(row.get("service_criticality") or "") == "tier_0",
            missing_critical_evidence=bool(missing_signals) or candidate.evidence_completeness < 1.0,
        )
    )
    return PRSProjectOpenChangeItem(
        change_id=str(row["change_id"]),
        snapshot_atom_id=str(row["snapshot_atom_id"]) if row.get("snapshot_atom_id") else None,
        pr_number=row.get("pr_number"),
        branch=change_payload.get("branch"),
        change_score=int(row["score"]),
        band=str(row["band"]),
        impact_weight=float(row.get("impact_weight") or 1.0),
        projected_project_score=projection.project_score_if_merged,
        gate_recommendation=projection.gate_recommendation,
        top_driver_codes=[reason.code for reason in reasons[:3]],
        improvement_codes=missing_signals[:3] or [f"address_{reason.code}" for reason in reasons[:3]],
        change_status=str(row.get("change_status") or "open"),
        last_event_at=row["computed_at"],
    )


async def _project_change_item(org_id: int, project_rows: list[dict[str, Any]], row: dict[str, Any], neo_dep: Neo4jClient) -> PRSProjectOpenChangeItem:
    """Deprecated single-row path kept for backwards compatibility / tests.

    Production callers should batch via `_fetch_payloads_and_changes_for_ids`
    and feed `_project_change_item_from_prefetch`.
    """
    payload = await _get_latest_payload(neo_dep, org_id=org_id, change_id=str(row["change_id"]))
    change = await _get_change(neo_dep, org_id=org_id, change_id=str(row["change_id"]))
    snapshot_rows = [_as_change_snapshot_row(item) for item in project_rows]
    return _project_change_item_from_prefetch(
        org_id=org_id,
        project_snapshot_rows=snapshot_rows,
        row=row,
        payload=payload,
        change=change,
    )


async def get_project_changes_service(
    *,
    project_id: str,
    claims: JWTClaims,
    neo_dep: Neo4jClient,
    status_filter: Literal["open", "merged", "all"],
    limit: int,
    cursor: str | None,
) -> PRSProjectOpenChangesResponse:
    org_id = require_org_access(claims, claims.org_id)
    aw = await audit_writer()
    # See list_changes_service: filter by latest-per-change first, then apply
    # status filter on the latest row so the response reflects current state.
    inner_filters = ["org_id = $1", "project_id = $2"]
    args: list[Any] = [org_id, project_id]
    outer_filters: list[str] = []
    if status_filter != "all":
        outer_filters.append(f"change_status = ${len(args) + 1}")
        args.append(status_filter)
    if cursor is not None:
        outer_filters.append(f"change_id < ${len(args) + 1}")
        args.append(cursor)
    args.append(limit)
    outer_where = (" WHERE " + " AND ".join(outer_filters)) if outer_filters else ""
    rows = await aw.pool.fetch(
        f"""
        WITH latest AS (
            SELECT DISTINCT ON (change_id) *
            FROM readiness_timeseries
            WHERE {" AND ".join(inner_filters)}
            ORDER BY change_id, computed_at DESC
        )
        SELECT *, NULL::text AS branch
        FROM latest
        {outer_where}
        ORDER BY computed_at DESC
        LIMIT ${len(args)}
        """,
        *args,
    )
    records = [dict(row) for row in rows]
    change_ids = [str(record["change_id"]) for record in records]
    prefetched = await _fetch_payloads_and_changes_for_ids(
        neo_dep, org_id=org_id, change_ids=change_ids
    )
    snapshot_rows = [_as_change_snapshot_row(record) for record in records]
    items: list[PRSProjectOpenChangeItem] = []
    for record in records:
        cid = str(record["change_id"])
        bundle = prefetched.get(cid) or {}
        items.append(
            _project_change_item_from_prefetch(
                org_id=org_id,
                project_snapshot_rows=snapshot_rows,
                row=record,
                payload=_payload_from_atom(bundle.get("atom")),
                change=bundle.get("change"),
            )
        )
    next_cursor = items[-1].change_id if len(items) == limit else None
    return PRSProjectOpenChangesResponse(
        project_id=project_id,
        items=items,
        next_cursor=next_cursor,
        count=len(items),
        status="ok" if items else "awaiting_data",
        awaiting_data=not bool(items),
        message=None if items else "Readiness change data is not available for this project yet.",
    )


async def get_project_projection_service(
    *,
    project_id: str,
    change_id: str,
    claims: JWTClaims,
    neo_dep: Neo4jClient,
) -> PRSProjectionResponse:
    started = time.perf_counter()
    org_id = require_org_access(claims, claims.org_id)
    project_rows = await _load_project_rows(org_id=org_id, project_id=project_id, window="14d")
    row = next((item for item in project_rows if str(item["change_id"]) == change_id), None)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "projection change not found")
    payload = await _get_latest_payload(neo_dep, org_id=org_id, change_id=change_id)
    candidate = _as_change_snapshot_row(row)
    projection = compute_projection(
        ProjectionInputs(
            project_rows=[_as_change_snapshot_row(item) for item in project_rows if str(item["change_id"]) != change_id],
            candidate=candidate,
            candidate_reasons=payload.reasons,
            candidate_band=candidate.band,
            candidate_confidence=candidate.confidence,
            has_critical_risk=any(reason.severity == "critical" for reason in payload.reasons),
            has_kev_critical=False,
            has_tier0_autonomous=str(row.get("service_criticality") or "") == "tier_0",
            missing_critical_evidence=bool(payload.missing_signals) or candidate.evidence_completeness < 1.0,
        )
    )
    _observe(API_PRS_READ_PROJECTION_TOTAL, API_PRS_READ_PROJECTION_LATENCY_MS, org_id=org_id, status_value="ok", started=started)
    BRAIN_PRS_PROJECTION_COMPUTE_TOTAL.labels(str(org_id), "ok").inc()
    BRAIN_PRS_PROJECTION_COMPUTE_LATENCY_MS.labels(str(org_id), "ok").observe((time.perf_counter() - started) * 1000.0)
    return PRSProjectionResponse.model_validate(projection.model_dump(mode="json"))


async def get_readiness_timeseries_service(
    *,
    claims: JWTClaims,
    view: Literal["sprint", "release_window", "service", "agent_kind", "team"],
    from_: date,
    to: date,
    service_id: str | None,
    sprint_id: str | None,
    release_window_id: str | None,
    agent_kind: str | None,
) -> ReadinessTimeseriesResponse:
    started = time.perf_counter()
    org_id = require_org_access(claims, claims.org_id)
    aw = await audit_writer()
    filters = ["org_id = $1", "computed_at::date >= $2", "computed_at::date <= $3"]
    args: list[object] = [org_id, from_, to]
    if service_id:
        filters.append(f"service_id = ${len(args) + 1}")
        args.append(service_id)
    if sprint_id:
        filters.append(f"sprint_id = ${len(args) + 1}")
        args.append(sprint_id)
    if release_window_id:
        filters.append(f"release_window_id = ${len(args) + 1}")
        args.append(release_window_id)
    if agent_kind:
        filters.append(f"agent_kind = ${len(args) + 1}")
        args.append(agent_kind)
    group_expr = {
        "sprint": """
            COALESCE(NULLIF(sprint_id, ''), to_char(date_trunc('week', computed_at), 'IYYY-"W"IW')) AS sprint_id,
            date_trunc('week', computed_at)::date AS sprint_start,
            (date_trunc('week', computed_at)::date + 6) AS sprint_end,
            NULL::text AS release_window_id,
            NULL::text AS service_id,
            NULL::text AS agent_kind
        """,
        "team": """
            COALESCE(NULLIF(sprint_id, ''), to_char(date_trunc('week', computed_at), 'IYYY-"W"IW')) AS sprint_id,
            date_trunc('week', computed_at)::date AS sprint_start,
            (date_trunc('week', computed_at)::date + 6) AS sprint_end,
            NULL::text AS release_window_id,
            NULL::text AS service_id,
            NULL::text AS agent_kind
        """,
        "release_window": """
            NULL::text AS sprint_id,
            NULL::date AS sprint_start,
            NULL::date AS sprint_end,
            COALESCE(release_window_id, 'unknown') AS release_window_id,
            NULL::text AS service_id,
            NULL::text AS agent_kind
        """,
        "service": """
            NULL::text AS sprint_id,
            NULL::date AS sprint_start,
            NULL::date AS sprint_end,
            NULL::text AS release_window_id,
            COALESCE(service_id, 'unknown') AS service_id,
            NULL::text AS agent_kind
        """,
        "agent_kind": """
            NULL::text AS sprint_id,
            NULL::date AS sprint_start,
            NULL::date AS sprint_end,
            NULL::text AS release_window_id,
            NULL::text AS service_id,
            COALESCE(agent_kind, 'human') AS agent_kind
        """,
    }[view]
    rows = await aw.pool.fetch(
        f"""
        WITH filtered AS (
            SELECT *
            FROM readiness_timeseries
            WHERE {" AND ".join(filters)}
        ),
        latest AS (
            SELECT DISTINCT ON (change_id) *
            FROM filtered
            ORDER BY change_id, computed_at DESC
        ),
        grouped AS (
            SELECT
                {group_expr},
                score,
                band,
                confidence
            FROM latest
        )
        SELECT
            sprint_id,
            sprint_start,
            sprint_end,
            release_window_id,
            service_id,
            agent_kind,
            COUNT(*)::int AS n_changes,
            AVG(score)::float AS mean_score,
            percentile_cont(0.5) WITHIN GROUP (ORDER BY score)::float AS p50_score,
            percentile_cont(0.9) WITHIN GROUP (ORDER BY score)::float AS p90_score,
            percentile_cont(0.1) WITHIN GROUP (ORDER BY score)::float AS p10_score,
            AVG((band = 'ready')::int)::float AS pct_ready,
            AVG((band = 'warn')::int)::float AS pct_warn,
            AVG((band = 'blocked')::int)::float AS pct_blocked,
            AVG(confidence)::float AS mean_confidence,
            0::int AS n_incidents_post_merge,
            0::int AS n_rollbacks_post_merge
        FROM grouped
        GROUP BY sprint_id, sprint_start, sprint_end, release_window_id, service_id, agent_kind
        ORDER BY COALESCE(sprint_start, DATE '1970-01-01'), release_window_id, service_id, agent_kind
        """,
        *args,
    )
    _observe(API_PRS_READ_TIMESERIES_TOTAL, API_PRS_READ_TIMESERIES_LATENCY_MS, org_id=org_id, status_value="ok", started=started)
    return ReadinessTimeseriesResponse(view=view, items=[ReadinessTimeseriesItem.model_validate(dict(row)) for row in rows])


async def get_readiness_weights_service(*, claims: JWTClaims) -> ReadinessWeightsResponse:
    started = time.perf_counter()
    org_id = require_org_access(claims, claims.org_id)
    aw = await audit_writer()
    row = await aw.pool.fetchrow(
        """
        SELECT org_id, version, weights, thresholds, fit_at, n_samples, fit_metrics
        FROM readiness_weights_history
        WHERE org_id = $1
        ORDER BY fit_at DESC
        LIMIT 1
        """,
        org_id,
    )
    if not row:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "weights not found")
    payload = dict(row)
    payload["weights"] = _coerce_json(payload.get("weights"), {})
    payload["thresholds"] = _coerce_json(payload.get("thresholds"), {})
    payload["fit_metrics"] = _coerce_json(payload.get("fit_metrics"), {})
    _observe(API_PRS_READ_WEIGHTS_TOTAL, API_PRS_READ_WEIGHTS_LATENCY_MS, org_id=org_id, status_value="ok", started=started)
    return ReadinessWeightsResponse.model_validate(payload)


def apply_v1_deprecation_headers(
    *,
    response: Response,
    route: str,
    successor: str,
    flags: PRSFlags | None = None,
    now: datetime | None = None,
) -> None:
    flags = flags or prs_flags()
    current = now or datetime.now(UTC)
    if flags.PRS_V1_SUNSET_AT and current >= flags.PRS_V1_SUNSET_AT:
        raise HTTPException(status.HTTP_410_GONE, "PRS v1 removed; use /v2")
    response.headers["Deprecation"] = "true"
    if flags.PRS_V1_SUNSET_AT:
        response.headers["Sunset"] = format_datetime(flags.PRS_V1_SUNSET_AT.astimezone(UTC), usegmt=True)
    response.headers["Link"] = f"</v2{successor}>; rel=\"successor-version\""
    PRS_V1_DEPRECATED_CALLS_TOTAL.labels(route).inc()


def log_v1_deprecated_call(*, route: str, claims: JWTClaims) -> None:
    _deprecated_log.info(
        "prs.v1.deprecated_call",
        route=route,
        sub=claims.sub,
        org_id=claims.org_id,
    )
