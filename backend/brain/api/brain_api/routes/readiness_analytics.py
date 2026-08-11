"""Readiness analytics routes."""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.metrics import READINESS_API_LATENCY
from brain_api.services.prs_v1_shim import (
    ReadinessTimeseriesResponse,
    ReadinessWeightsResponse,
    apply_v1_deprecation_headers,
    get_readiness_timeseries_service,
    get_readiness_weights_service,
    log_v1_deprecated_call,
)

router = APIRouter(tags=["readiness-analytics"])


class ReadinessTimeseriesItem(BaseModel):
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
    view: Literal["sprint", "release_window", "service", "agent_kind", "team"]
    items: list[ReadinessTimeseriesItem]


class ReadinessWeightsResponse(BaseModel):
    org_id: int
    version: str
    weights: dict[str, float]
    thresholds: dict[str, Any]
    fit_at: datetime
    n_samples: int
    fit_metrics: dict[str, Any]


@router.get("/v1/readiness/timeseries", response_model=ReadinessTimeseriesResponse)
async def get_timeseries(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    response: Response,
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
    apply_v1_deprecation_headers(response=response, route="/v1/readiness/timeseries", successor="/readiness/timeseries")
    log_v1_deprecated_call(route="/v1/readiness/timeseries", claims=claims)
    aw = await audit_writer()
    await aw.append(
        org_id=require_org_access(claims, claims.org_id),
        actor=claims.sub,
        surface="GET /v1/readiness/timeseries",
        payload={"view": view, "from": from_.isoformat(), "to": to.isoformat()},
        request_id=claims.request_id,
    )
    return result


@router.get("/v1/readiness/weights", response_model=ReadinessWeightsResponse)
async def get_weights(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    response: Response,
) -> ReadinessWeightsResponse:
    result = await get_readiness_weights_service(claims=claims)
    apply_v1_deprecation_headers(response=response, route="/v1/readiness/weights", successor="/readiness/weights")
    log_v1_deprecated_call(route="/v1/readiness/weights", claims=claims)
    return result


@router.get("/v1/orgs/{org_id}/readiness/weights", response_model=ReadinessWeightsResponse)
async def get_org_weights(
    org_id: int,
    response: Response,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> ReadinessWeightsResponse:
    oid = require_org_access(claims, org_id)
    if oid != claims.org_id and claims.role != "admin":
        raise HTTPException(403, "weights not found")
    result = await get_readiness_weights_service(claims=claims.model_copy(update={"org_id": oid}))
    apply_v1_deprecation_headers(response=response, route="/v1/orgs/{org_id}/readiness/weights", successor="/readiness/weights")
    log_v1_deprecated_call(route="/v1/orgs/{org_id}/readiness/weights", claims=claims)
    return result
