# SCA v2.5 - Spec §12 REST API routes
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ai_engine.sca_intelligence.agents.copilot_agent import FinalTokenEvent, ToolUsedEvent, stream_answer
from ai_engine.sca_intelligence.agents.explainer_agent import explain as explain_finding
from ai_engine.sca_intelligence.agents.remediator_agent import remediate as remediate_finding
from ai_engine.sca_intelligence.agents.semantic_reachability_agent import assess as assess_reachability
from ai_engine.sca_intelligence.flags import (
    COPILOT_ENV,
    EXPLAIN_ENV,
    REMEDIATE_ENV,
    SEMANTIC_REACHABILITY_ENV,
    layer_enabled,
)
from ai_engine.sca_intelligence.tools import finding_key, set_session_result
from api.v1.schemas.sca_intelligence import (
    CopilotRequest,
    ExplainRequest,
    FeedbackRequest,
    LLMAugmentationModel,
    RemediateRequest,
    SemanticReachabilityRequest,
)
from database.db import get_db
from database.models.sca_ai import SCAAIFeedback
from services.rbac import OrgMemberContext, get_current_user, require_org_permission
from services.sca.models import PackageFinding, VerifyDependenciesResult

router = APIRouter(prefix="/sca/intelligence")

_MAX_DETERMINISTIC_RESULT_JSON_CHARS = 1_048_576

_gov_analyze = Depends(require_org_permission("governance", "analyze"))
_sca_intel_use = Depends(require_org_permission("sca_intelligence", "use"))


def _raise_if_deterministic_result_oversized(result: VerifyDependenciesResult) -> None:
    dumped = json.dumps(result.model_dump(mode="json"), sort_keys=True, default=str)
    if len(dumped) > _MAX_DETERMINISTIC_RESULT_JSON_CHARS:
        raise HTTPException(status_code=413, detail="deterministic_result_too_large")


def _raising_if_finding_id_too_long(finding_id: str) -> None:
    if len(finding_id) > 512:
        raise HTTPException(status_code=422, detail="finding_id_too_long")


def _finding(result: VerifyDependenciesResult, finding_id: str) -> PackageFinding:
    for package in result.blocked_packages + result.risky_packages:
        if finding_key(package) == finding_id:
            return package
    raise HTTPException(status_code=404, detail="finding_not_found")


@router.post("/explain", response_model=LLMAugmentationModel)
async def explain(
    body: ExplainRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
    _: OrgMemberContext = _sca_intel_use,
):
    if not layer_enabled(EXPLAIN_ENV):
        raise HTTPException(status_code=404, detail="layer not enabled")
    _raise_if_deterministic_result_oversized(body.deterministic_result)
    augmentation = await explain_finding(
        finding=_finding(body.deterministic_result, body.finding_id),
        result=body.deterministic_result,
        audience=body.audience,
        org_id=ctx.org_id,
        run_id=body.run_id,
        db=db,
    )
    if augmentation is None:
        raise HTTPException(status_code=404, detail="augmentation_unavailable")
    return augmentation.model_dump(mode="json")


@router.post("/remediate")
async def remediate(
    body: RemediateRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
    _: OrgMemberContext = _sca_intel_use,
):
    if not layer_enabled(REMEDIATE_ENV):
        raise HTTPException(status_code=404, detail="layer not enabled")
    _raising_if_finding_id_too_long(body.finding_id)
    _raise_if_deterministic_result_oversized(body.deterministic_result)
    candidates = await remediate_finding(
        finding=_finding(body.deterministic_result, body.finding_id),
        result=body.deterministic_result,
        package_manager="unknown",
        org_id=ctx.org_id,
        user_id=int(user["id"]) if user.get("id") is not None else None,
        max_candidates=body.max_candidates,
        db=db,
    )
    return [candidate.model_dump(mode="json") for candidate in candidates]


@router.post("/semantic_reachability")
async def semantic_reachability(
    body: SemanticReachabilityRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
    _: OrgMemberContext = _sca_intel_use,
):
    if not layer_enabled(SEMANTIC_REACHABILITY_ENV):
        raise HTTPException(status_code=404, detail="layer not enabled")
    _raising_if_finding_id_too_long(body.finding_id)
    _raise_if_deterministic_result_oversized(body.deterministic_result)
    hint = await assess_reachability(
        finding=_finding(body.deterministic_result, body.finding_id),
        result=body.deterministic_result,
        org_id=ctx.org_id,
        db=db,
    )
    return hint.model_dump(mode="json") if hint else None


@router.post("/copilot")
async def copilot(
    body: CopilotRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
    _: OrgMemberContext = _sca_intel_use,
):
    if not layer_enabled(COPILOT_ENV):
        raise HTTPException(status_code=404, detail="layer not enabled")
    if body.scope.org_id != ctx.org_id:
        raise HTTPException(status_code=403, detail="scope org mismatch")
    _raise_if_deterministic_result_oversized(body.deterministic_result)
    set_session_result(ctx.org_id, body.deterministic_result)

    async def _events():
        async for event in stream_answer(
            session_id=body.session_id,
            question=body.question,
            scope=body.scope.model_dump(mode="json"),
            org_id=ctx.org_id,
            user_id=int(user["id"]) if user.get("id") is not None else None,
            db=db,
        ):
            if not isinstance(event, (ToolUsedEvent, FinalTokenEvent)):
                raise RuntimeError("invalid copilot event")
            data = event.model_dump(mode="json")
            event_type = data.pop("type")
            yield f"event: {event_type}\ndata: {json.dumps(data, sort_keys=True)}\n\n"

    return StreamingResponse(_events(), media_type="text/event-stream")


@router.post("/feedback")
def feedback(
    body: FeedbackRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
    _: OrgMemberContext = _sca_intel_use,
):
    row = SCAAIFeedback(
        org_id=ctx.org_id,
        user_id=int(user["id"]) if user.get("id") is not None else None,
        invocation_id=body.invocation_id,
        finding_id=body.finding_id,
        rating=body.rating,
        comment=body.comment,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"id": int(row.id)}
