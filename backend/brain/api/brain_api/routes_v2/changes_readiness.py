from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query

from brain_assembler.strategies.readiness_explain import TargetSurface
from brain_api.dependencies.auth import JWTClaims, get_jwt_claims
from brain_api.governance.audit import audit_writer
from brain_api.neo4j_client import Neo4jClient
from brain_api.redis_client import RedisClient
from brain_api.redpanda_client import RedpandaProducer
from brain_api.routes_v2._deps import (
    get_neo_dependency,
    get_redis_dependency,
    get_redpanda_dependency,
    require_prs_v2_enabled,
)
from brain_api.services.prs_v1_shim import (
    PRSChangeHistoryResponse,
    PRSChangeReadResponse,
    PRSExplainResponse,
    PRSRecomputeAck,
    ReadinessPreviewRequest,
    get_change_explain_service,
    get_change_history_service,
    get_change_readiness_service,
    post_change_preview_service,
    post_change_recompute_service,
)

router = APIRouter(tags=["prs-v2"], dependencies=[Depends(require_prs_v2_enabled)])


@router.get("/changes/{change_id}/readiness", response_model=PRSChangeReadResponse)
async def get_change_readiness(
    change_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
) -> PRSChangeReadResponse:
    result = await get_change_readiness_service(change_id=change_id, claims=claims, neo_dep=neo_dep, redis_dep=redis_dep)
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/changes/{change_id}/readiness",
        payload={"change_id": change_id},
        request_id=claims.request_id,
    )
    return result


@router.get("/changes/{change_id}/readiness/history", response_model=PRSChangeHistoryResponse)
async def get_change_readiness_history(
    change_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    limit: int = Query(50, ge=1, le=200),
    before: datetime | None = None,
) -> PRSChangeHistoryResponse:
    result = await get_change_history_service(
        change_id=change_id,
        claims=claims,
        neo_dep=neo_dep,
        limit=limit,
        before=before,
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/changes/{change_id}/readiness/history",
        payload={"change_id": change_id, "limit": limit},
        request_id=claims.request_id,
    )
    return result


@router.post("/changes/{change_id}/readiness/preview", response_model=PRSChangeReadResponse)
async def post_change_readiness_preview(
    change_id: Annotated[str, Path(min_length=1, max_length=128)],
    body: ReadinessPreviewRequest,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
) -> PRSChangeReadResponse:
    result = await post_change_preview_service(
        change_id=change_id,
        body=body,
        claims=claims,
        neo_dep=neo_dep,
        redis_dep=redis_dep,
        now_fn=lambda: datetime.now(UTC),
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"POST /v2/changes/{change_id}/readiness/preview",
        payload={"change_id": change_id, "agent_id": body.agent.id},
        request_id=claims.request_id,
    )
    return result


@router.get("/changes/{change_id}/readiness/explain", response_model=PRSExplainResponse)
async def get_change_readiness_explain(
    change_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
    target_surface: TargetSurface = "ui",
) -> PRSExplainResponse:
    result = await get_change_explain_service(
        change_id=change_id,
        claims=claims,
        target_surface=target_surface,
        neo_dep=neo_dep,
        redis_dep=redis_dep,
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/changes/{change_id}/readiness/explain",
        payload={"change_id": change_id, "target_surface": target_surface},
        request_id=claims.request_id,
    )
    return result


@router.post("/changes/{change_id}/readiness/recompute", status_code=202, response_model=PRSRecomputeAck)
async def post_change_readiness_recompute(
    change_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
    producer_dep: Annotated[RedpandaProducer, Depends(get_redpanda_dependency)],
) -> PRSRecomputeAck:
    result = await post_change_recompute_service(
        change_id=change_id,
        claims=claims,
        redis_dep=redis_dep,
        producer_dep=producer_dep,
        now_fn=lambda: datetime.now(UTC),
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"POST /v2/changes/{change_id}/readiness/recompute",
        payload={"change_id": change_id, "accepted": result.accepted, "request_id": result.request_id},
        request_id=claims.request_id,
    )
    return result
