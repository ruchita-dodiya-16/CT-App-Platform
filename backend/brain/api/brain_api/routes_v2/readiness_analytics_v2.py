from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims
from brain_api.governance.audit import audit_writer
from brain_api.routes_v2._deps import require_prs_v2_enabled
from brain_api.services.prs_v1_shim import (
    ReadinessTimeseriesResponse,
    ReadinessWeightsResponse,
    get_readiness_timeseries_service,
    get_readiness_weights_service,
)

router = APIRouter(tags=["prs-v2"], dependencies=[Depends(require_prs_v2_enabled)])


@router.get("/readiness/timeseries", response_model=ReadinessTimeseriesResponse)
async def get_timeseries_v2(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    view: Literal["sprint", "release_window", "service", "agent_kind", "team"] = "sprint",
    from_: date = Query(alias="from"),
    to: date = Query(),
    service_id: str | None = None,
    sprint_id: str | None = None,
    release_window_id: str | None = None,
    agent_kind: str | None = None,
) -> ReadinessTimeseriesResponse:
    result = await get_readiness_timeseries_service(
        claims=claims,
        view=view,
        from_=from_,
        to=to,
        service_id=service_id,
        sprint_id=sprint_id,
        release_window_id=release_window_id,
        agent_kind=agent_kind,
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface="GET /v2/readiness/timeseries",
        payload={"view": view, "from": from_.isoformat(), "to": to.isoformat()},
        request_id=claims.request_id,
    )
    return result


@router.get("/readiness/weights", response_model=ReadinessWeightsResponse)
async def get_weights_v2(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> ReadinessWeightsResponse:
    result = await get_readiness_weights_service(claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface="GET /v2/readiness/weights",
        payload={"org_id": claims.org_id},
        request_id=claims.request_id,
    )
    return result
