"""Readiness routes."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Any, Callable, Literal

from brain_assembler.strategies.readiness_explain import get_llm_client
from brain_core.atoms.readiness import (
    ReadinessBand,
    ReadinessContradiction,
    ReadinessPrecedent,
    ReadinessReason,
    ReadinessSnapshotPayload,
)
from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from brain_api.dependencies.auth import (
    JWTClaims,
    get_jwt_claims,
    require_org_access,
)
from brain_api.governance.audit import audit_writer
from brain_api.neo4j_client import Neo4jClient, neo4j_client
from brain_api.redis_client import RedisClient, redis_client
from brain_api.redpanda_client import RedpandaProducer, redpanda_producer
from brain_api.services.prs_v1_shim import (
    PRSChangeHistoryResponse,
    PRSChangeReadResponse,
    PRSExplainResponse,
    PRSRecomputeAck,
    ReadinessPreviewRequest as V2ReadinessPreviewRequest,
    apply_v1_deprecation_headers,
    get_change_explain_service,
    get_change_history_service,
    get_change_readiness_service,
    log_v1_deprecated_call,
    post_change_preview_service,
    post_change_recompute_service,
)

router = APIRouter(tags=["readiness"])


class ReadinessReadResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["readiness.v2"] = "readiness.v2"
    change_id: str
    org_id: int
    score: int = Field(ge=0, le=100)
    score_unit: float = Field(ge=0.0, le=1.0)
    band: ReadinessBand
    confidence: float = Field(ge=0.0, le=1.0)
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
    evidence_atom_ids: list[str]
    narrative: str | None = None
    degraded: bool
    degraded_reason: str | None = None
    compute_latency_ms: int = 0
    computed_at: datetime
    snapshot_atom_id: str | None
    triggering_atom_id: str | None = None
    triggering_event_kind: str | None = None


class ReadinessHistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_atom_id: str
    computed_at: datetime
    score: int
    band: ReadinessBand
    confidence: float
    weights_version: str
    triggering_atom_id: str | None
    degraded: bool


class ReadinessHistoryResponse(BaseModel):
    change_id: str
    items: list[ReadinessHistoryItem]
    next_cursor: datetime | None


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


class ReadinessExplainResponse(ReadinessReadResponse):
    pass


class RecomputeAck(BaseModel):
    request_id: str
    accepted: bool
    debounce_remaining_s: int


async def get_neo_dependency() -> Neo4jClient:
    return await neo4j_client()


async def get_redis_dependency() -> RedisClient:
    return await redis_client()


async def get_redpanda_dependency() -> RedpandaProducer:
    return await redpanda_producer()


def get_llm_dependency() -> Any:
    return get_llm_client()


def get_now_fn() -> Callable[[], datetime]:
    return lambda: datetime.now(UTC)


def _response_from_payload(
    *,
    change_id: str,
    org_id: int,
    payload: ReadinessSnapshotPayload,
) -> ReadinessReadResponse:
    return ReadinessReadResponse(
        change_id=change_id,
        org_id=org_id,
        score=payload.score,
        score_unit=payload.score_unit,
        band=payload.band,
        confidence=payload.confidence,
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
        evidence_atom_ids=payload.evidence_atom_ids,
        narrative=payload.narrative,
        degraded=payload.degraded,
        degraded_reason=payload.degraded_reason,
        compute_latency_ms=payload.compute_latency_ms,
        computed_at=payload.computed_at,
        snapshot_atom_id=payload.snapshot_atom_id,
        triggering_atom_id=payload.triggering_atom_id,
        triggering_event_kind=payload.triggering_event_kind,
    )


def _project_part11(response: ReadinessReadResponse, change: dict[str, Any]) -> dict[str, Any]:
    payload = change.get("payload") or {}
    return {
        "author_identity": payload.get("primary_owner") or change.get("primary_owner"),
        "basis_for_change": {
            "change_id": response.change_id,
            "evidence_atom_ids": response.evidence_atom_ids,
        },
        "evidence_of_review": {
            "review_atom_ids": [item.atom_ids for item in response.reasons if item.code == "human_review_complete"],
            "human_review_component": response.components.get("human_review"),
        },
        "risk_assessment": {
            "risk_component": response.components.get("risk"),
            "reasons": [item.model_dump(mode="json") for item in response.reasons],
        },
        "policy_conformance": {
            "plan_check_component": response.components.get("plan_check"),
        },
        "tamper_evident_audit": change.get("audit_chain_id"),
        "decision_record": {
            "snapshot_atom_id": response.snapshot_atom_id,
            "triggering_atom_id": response.triggering_atom_id,
        },
        "reproducibility": {
            "weights_version": response.weights_version,
            "snapshot_atom_id": response.snapshot_atom_id,
        },
    }


@router.get("/v1/changes/{change_id}/readiness", response_model=PRSChangeReadResponse)
async def get_readiness(
    change_id: Annotated[str, Path(min_length=1)],
    request: Request,
    response: Response,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
    org_id: int | None = Query(default=None),
) -> Any:
    result = await get_change_readiness_service(change_id=change_id, claims=claims, neo_dep=neo_dep, redis_dep=redis_dep)
    apply_v1_deprecation_headers(response=response, route="/v1/changes/{change_id}/readiness", successor=f"/changes/{change_id}/readiness")
    log_v1_deprecated_call(route="/v1/changes/{change_id}/readiness", claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=require_org_access(claims, org_id if org_id is not None else claims.org_id),
        actor=claims.sub,
        surface=f"GET /v1/changes/{change_id}/readiness",
        payload={"change_id": change_id},
        request_id=claims.request_id,
    )
    return result


@router.get("/v1/changes/{change_id}/readiness/history", response_model=PRSChangeHistoryResponse)
async def get_readiness_history(
    change_id: Annotated[str, Path(min_length=1)],
    response: Response,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
    org_id: int | None = Query(default=None),
) -> PRSChangeHistoryResponse:
    result = await get_change_history_service(
        change_id=change_id,
        claims=claims,
        neo_dep=await neo4j_client(),
        limit=limit,
        before=before,
    )
    apply_v1_deprecation_headers(response=response, route="/v1/changes/{change_id}/readiness/history", successor=f"/changes/{change_id}/readiness/history")
    log_v1_deprecated_call(route="/v1/changes/{change_id}/readiness/history", claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=require_org_access(claims, org_id if org_id is not None else claims.org_id),
        actor=claims.sub,
        surface=f"GET /v1/changes/{change_id}/readiness/history",
        payload={"change_id": change_id, "limit": limit, "before": before.isoformat() if before else None},
        request_id=claims.request_id,
    )
    return result


@router.post("/v1/changes/{change_id}/readiness/preview", response_model=PRSChangeReadResponse)
async def post_readiness_preview(
    change_id: Annotated[str, Path(min_length=1)],
    body: V2ReadinessPreviewRequest,
    response: Response,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
    now_fn: Annotated[Callable[[], datetime], Depends(get_now_fn)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    org_id: int | None = Query(default=None),
) -> PRSChangeReadResponse:
    result = await post_change_preview_service(
        change_id=change_id,
        body=body,
        claims=claims,
        neo_dep=neo_dep,
        redis_dep=redis_dep,
        now_fn=now_fn,
    )
    apply_v1_deprecation_headers(response=response, route="/v1/changes/{change_id}/readiness/preview", successor=f"/changes/{change_id}/readiness/preview")
    log_v1_deprecated_call(route="/v1/changes/{change_id}/readiness/preview", claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=require_org_access(claims, org_id if org_id is not None else claims.org_id),
        actor=claims.sub,
        surface=f"POST /v1/changes/{change_id}/readiness/preview",
        payload={"change_id": change_id, "agent_id": body.agent.id},
        request_id=claims.request_id,
    )
    return result


@router.get("/v1/changes/{change_id}/readiness/explain", response_model=PRSExplainResponse)
async def get_readiness_explain(
    change_id: Annotated[str, Path(min_length=1)],
    response: Response,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    llm_dep: Annotated[Any, Depends(get_llm_dependency)],
    org_id: int | None = Query(default=None),
) -> PRSExplainResponse:
    _ = llm_dep
    result = await get_change_explain_service(
        change_id=change_id,
        claims=claims,
        target_surface="ui",
        neo_dep=neo_dep,
        redis_dep=await redis_client(),
    )
    apply_v1_deprecation_headers(response=response, route="/v1/changes/{change_id}/readiness/explain", successor=f"/changes/{change_id}/readiness/explain")
    log_v1_deprecated_call(route="/v1/changes/{change_id}/readiness/explain", claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=require_org_access(claims, org_id if org_id is not None else claims.org_id),
        actor=claims.sub,
        surface=f"GET /v1/changes/{change_id}/readiness/explain",
        payload={"change_id": change_id},
        request_id=claims.request_id,
    )
    return result


@router.post("/v1/changes/{change_id}/readiness/recompute", status_code=202, response_model=PRSRecomputeAck)
async def post_readiness_recompute(
    change_id: Annotated[str, Path(min_length=1)],
    response: Response,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
    producer_dep: Annotated[RedpandaProducer, Depends(get_redpanda_dependency)],
    now_fn: Annotated[Callable[[], datetime], Depends(get_now_fn)],
    org_id: int | None = Query(default=None),
) -> PRSRecomputeAck:
    result = await post_change_recompute_service(
        change_id=change_id,
        claims=claims,
        redis_dep=redis_dep,
        producer_dep=producer_dep,
        now_fn=now_fn,
    )
    apply_v1_deprecation_headers(response=response, route="/v1/changes/{change_id}/readiness/recompute", successor=f"/changes/{change_id}/readiness/recompute")
    log_v1_deprecated_call(route="/v1/changes/{change_id}/readiness/recompute", claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=require_org_access(claims, org_id if org_id is not None else claims.org_id),
        actor=claims.sub,
        surface=f"POST /v1/changes/{change_id}/readiness/recompute",
        payload={"change_id": change_id, "accepted": result.accepted, "request_id": result.request_id},
        request_id=claims.request_id,
    )
    return result


