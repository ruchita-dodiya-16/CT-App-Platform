from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status

from services.prs import (
    PRSCIGateDecision,
    PRSCIGateRequest,
    PRSMcpReadinessRequest,
    PRSMcpReadinessResponse,
    PRSPresentationRequest,
    PRSPublicPresentationResponse,
    PRSPublicProjectChangesResponse,
    PRSPublicProjectSummaryResponse,
    PRSPublicProjectTimeseriesResponse,
    PRSServiceError,
    evaluate_ci_gate,
    get_presentation_for_user,
    get_project_summary_for_user,
    get_project_timeseries_for_user,
    list_project_changes_for_user,
    render_mcp_readiness,
)
from services.rbac import OrgMemberContext, get_current_user, require_org_permission

router = APIRouter(prefix="/prs", tags=["PRS"])

_projects_read = Depends(require_org_permission("projects", "read"))
_gov_analyze = Depends(require_org_permission("governance", "analyze"))


def _translate_prs_error(exc: PRSServiceError) -> HTTPException:
    return HTTPException(status_code=exc.status_code, detail=exc.detail)


@router.get("/projects/{project_id}/summary", response_model=PRSPublicProjectSummaryResponse)
async def get_project_summary(
    project_id: str,
    window: Literal["7d", "14d", "30d"] = Query("14d"),
    user: dict = Depends(get_current_user),
    _ctx: OrgMemberContext = _projects_read,
) -> PRSPublicProjectSummaryResponse:
    try:
        return await get_project_summary_for_user(
            user=user,
            project_id=project_id,
            window=window,
        )
    except PRSServiceError as exc:
        raise _translate_prs_error(exc) from exc


@router.get("/projects/{project_id}/timeseries", response_model=PRSPublicProjectTimeseriesResponse)
async def get_project_timeseries(
    project_id: str,
    view: Literal["sprint", "week", "day"] = Query("day"),
    from_: str = Query(..., alias="from"),
    to: str = Query(...),
    user: dict = Depends(get_current_user),
    _ctx: OrgMemberContext = _projects_read,
) -> PRSPublicProjectTimeseriesResponse:
    try:
        return await get_project_timeseries_for_user(
            user=user,
            project_id=project_id,
            view=view,
            from_=from_,
            to=to,
        )
    except PRSServiceError as exc:
        raise _translate_prs_error(exc) from exc


@router.get("/projects/{project_id}/changes", response_model=PRSPublicProjectChangesResponse)
async def get_project_changes(
    project_id: str,
    status_filter: Literal["open", "merged", "all"] = Query("open", alias="status"),
    limit: int = Query(50, ge=1, le=50),
    cursor: str | None = Query(None),
    user: dict = Depends(get_current_user),
    _ctx: OrgMemberContext = _projects_read,
) -> PRSPublicProjectChangesResponse:
    try:
        return await list_project_changes_for_user(
            user=user,
            project_id=project_id,
            status_filter=status_filter,
            limit=limit,
            cursor=cursor,
        )
    except PRSServiceError as exc:
        raise _translate_prs_error(exc) from exc


@router.post("/presentation", response_model=PRSPublicPresentationResponse)
async def get_public_presentation(
    body: PRSPresentationRequest,
    user: dict = Depends(get_current_user),
    _ctx: OrgMemberContext = _projects_read,
) -> PRSPublicPresentationResponse:
    try:
        return await get_presentation_for_user(user=user, request=body)
    except PRSServiceError as exc:
        raise _translate_prs_error(exc) from exc


@router.post("/mcp/readiness", response_model=PRSMcpReadinessResponse)
async def get_mcp_readiness(
    body: PRSMcpReadinessRequest,
    user: dict = Depends(get_current_user),
    _ctx: OrgMemberContext = _gov_analyze,
) -> PRSMcpReadinessResponse:
    if int(user.get("org_id") or 0) != body.org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="requested org does not match caller organization",
        )
    try:
        return await render_mcp_readiness(request=body)
    except PRSServiceError as exc:
        raise _translate_prs_error(exc) from exc


@router.post("/ci/gate", response_model=PRSCIGateDecision)
async def get_ci_gate(
    body: PRSCIGateRequest,
    user: dict = Depends(get_current_user),
    _ctx: OrgMemberContext = _gov_analyze,
) -> PRSCIGateDecision:
    if int(user.get("org_id") or 0) != body.org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="requested org does not match caller organization",
        )
    try:
        return await evaluate_ci_gate(request=body)
    except PRSServiceError as exc:
        raise _translate_prs_error(exc) from exc
