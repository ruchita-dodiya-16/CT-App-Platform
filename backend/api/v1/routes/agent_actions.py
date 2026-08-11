"""Agent action provenance report proxy routes."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status

try:
    from api.v1.schemas.provenance import AgentActionsResponse
except ImportError:
    from api.v1.schemas.provenance import AgentLineageResponse as AgentActionsResponse
from services.rbac import get_current_user, require_org_permission

try:
    from services.brain_bridge import (
        fetch_agent_actions,
    )
    from services.brain_bridge import (
        flags as _brain_flags,
    )
except Exception:  # pragma: no cover
    _brain_flags = None  # type: ignore[assignment]
    fetch_agent_actions = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent-actions")

_agent_actions_read = Depends(require_org_permission("governance", "read"))


def _require_org_id(
    user: dict = Depends(get_current_user),
) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with an organisation",
        )
    return int(org_id)


@router.get("", response_model=AgentActionsResponse)
async def list_agent_actions(
    since: str | None = Query(None, description="ISO8601 or relative window, e.g. 90d"),
    human_review: bool | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_agent_actions_read,
):
    """Cross-agent provenance report for governance oversight."""
    if _brain_flags is None or not _brain_flags.provenance or fetch_agent_actions is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Provenance service is not enabled",
        )
    result = await fetch_agent_actions(
        org_id=org_id,
        since=since,
        human_review=human_review,
        limit=limit,
        jwt=user,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Agent actions service unavailable",
        )
    return AgentActionsResponse(**result)
