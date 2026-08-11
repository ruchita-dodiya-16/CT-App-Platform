from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims
from brain_api.governance.audit import audit_writer
from brain_api.neo4j_client import Neo4jClient
from brain_api.routes_v2._deps import get_neo_dependency, require_prs_v2_enabled
from brain_api.services.prs_v1_shim import (
    PRSProjectOpenChangesResponse,
    PRSProjectReadinessResponse,
    PRSProjectTimeseriesResponse,
    PRSProjectionResponse,
    get_project_changes_service,
    get_project_projection_service,
    get_project_readiness_service,
    get_project_timeseries_service,
)

router = APIRouter(tags=["projects-v2"], dependencies=[Depends(require_prs_v2_enabled)])


@router.get("/projects/{project_id}/readiness", response_model=PRSProjectReadinessResponse)
async def get_project_readiness(
    project_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    window: Literal["7d", "14d", "30d"] = "14d",
) -> PRSProjectReadinessResponse:
    result = await get_project_readiness_service(project_id=project_id, claims=claims, window=window)
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/projects/{project_id}/readiness",
        payload={"project_id": project_id, "window": window},
        request_id=claims.request_id,
    )
    return result


@router.get("/projects/{project_id}/readiness/timeseries", response_model=PRSProjectTimeseriesResponse)
async def get_project_timeseries(
    project_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    view: Literal["sprint", "week", "day"] = "day",
    from_: date = Query(alias="from"),
    to: date = Query(),
) -> PRSProjectTimeseriesResponse:
    result = await get_project_timeseries_service(project_id=project_id, claims=claims, view=view, from_=from_, to=to)
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/projects/{project_id}/readiness/timeseries",
        payload={"project_id": project_id, "view": view, "from": from_.isoformat(), "to": to.isoformat()},
        request_id=claims.request_id,
    )
    return result


@router.get("/projects/{project_id}/readiness/changes", response_model=PRSProjectOpenChangesResponse)
async def get_project_changes(
    project_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    status: Literal["open", "merged", "all"] = "open",
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
) -> PRSProjectOpenChangesResponse:
    result = await get_project_changes_service(
        project_id=project_id,
        claims=claims,
        neo_dep=neo_dep,
        status_filter=status,
        limit=limit,
        cursor=cursor,
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/projects/{project_id}/readiness/changes",
        payload={"project_id": project_id, "status": status, "limit": limit},
        request_id=claims.request_id,
    )
    return result


@router.get("/projects/{project_id}/readiness/projection", response_model=PRSProjectionResponse)
async def get_project_projection(
    project_id: Annotated[str, Path(min_length=1, max_length=128)],
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    neo_dep: Annotated[Neo4jClient, Depends(get_neo_dependency)],
    change_id: Annotated[str, Query(min_length=1, max_length=128)],
) -> PRSProjectionResponse:
    result = await get_project_projection_service(project_id=project_id, change_id=change_id, claims=claims, neo_dep=neo_dep)
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface=f"GET /v2/projects/{project_id}/readiness/projection",
        payload={"project_id": project_id, "change_id": change_id},
        request_id=claims.request_id,
    )
    return result
