from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.redis_client import RedisClient
from brain_api.routes_v2._deps import (
    get_broker_dependency,
    get_redis_dependency,
    require_broker_enabled,
    require_prs_v2_enabled,
)
from brain_api.services.prs_broker import PRSBroker, PRSPresentation, PRSPresentationRequest
from brain_api.services.prs_v1_shim import surface_authorized
from brain_api.services.prs_v1_shim import _rate_limit

router = APIRouter(tags=["prs-v2"], dependencies=[Depends(require_prs_v2_enabled), Depends(require_broker_enabled)])


@router.post("/prs/presentation", response_model=PRSPresentation)
async def post_presentation(
    body: PRSPresentationRequest,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    broker: Annotated[PRSBroker, Depends(get_broker_dependency)],
    redis_dep: Annotated[RedisClient, Depends(get_redis_dependency)],
) -> PRSPresentation:
    org_id = require_org_access(claims, body.org_id)
    if not surface_authorized(claims, body.target_surface):
        raise HTTPException(status_code=403, detail="surface not authorized")
    await _rate_limit(redis_dep, f"prs_presentation:{org_id}:{claims.sub}", per_min=60)
    scoped_body = body.model_copy(update={"org_id": org_id})
    result = await broker.render(scoped_body, scoped_body.target_surface, explain=True)
    aw = await audit_writer()
    await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v2/prs/presentation",
        payload={
            "project_id": scoped_body.project_id,
            "change_id": scoped_body.change_id,
            "target_surface": scoped_body.target_surface,
        },
        request_id=claims.request_id,
    )
    return result
