from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims
from brain_api.governance.audit import audit_writer
from brain_api.routes_v2._deps import require_prs_v2_enabled
from brain_api.services.prs_v1_shim import PRSChangeListResponse, list_changes_service

router = APIRouter(tags=["prs-v2"], dependencies=[Depends(require_prs_v2_enabled)])


@router.get("/changes", response_model=PRSChangeListResponse)
async def list_changes_v2(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    project_id: Annotated[str | None, Query(min_length=1, max_length=128)] = None,
    status: Literal["intent", "open", "merged", "closed", "rolled_back"] | None = None,
    band: Literal["ready", "warn", "blocked"] | None = None,
    limit: int = Query(50, ge=1, le=200),
    cursor: str | None = None,
) -> PRSChangeListResponse:
    result = await list_changes_service(
        claims=claims,
        project_id=project_id,
        status_filter=status,
        band=band,
        limit=limit,
        cursor=cursor,
    )
    aw = await audit_writer()
    await aw.append(
        org_id=claims.org_id,
        actor=claims.sub,
        surface="GET /v2/changes",
        payload={"project_id": project_id, "status": status, "band": band, "limit": limit},
        request_id=claims.request_id,
    )
    return result
