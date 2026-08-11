"""Provenance API routes — customer-facing lineage endpoints.

Delegates to Brain API via brain_bridge. All calls are flag-gated and
best-effort: if Brain is unavailable, the endpoint returns 503.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.v1.schemas.provenance import (
    AgentLineageResponse,
    ProvenanceLineageResponse,
)
from services.rbac import get_current_user, require_org_permission

try:
    from services.brain_bridge import (
        fetch_agent_lineage,
        fetch_provenance,
    )
    from services.brain_bridge import (
        flags as _brain_flags,
    )
except Exception:  # pragma: no cover
    _brain_flags = None  # type: ignore[assignment]
    fetch_provenance = None  # type: ignore[assignment]
    fetch_agent_lineage = None  # type: ignore[assignment]

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/provenance")

_prov_read = Depends(require_org_permission("governance", "read"))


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


@router.get(
    "/changes/{change_id}",
    response_model=ProvenanceLineageResponse,
)
async def get_change_provenance(
    change_id: str,
    explain: bool = Query(False),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_prov_read,
):
    """Full change lineage — answers the five provenance questions."""
    if _brain_flags is None or not _brain_flags.provenance:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Provenance service is not enabled",
        )
    result = await fetch_provenance(
        org_id=org_id,
        change_id=change_id,
        explain=explain,
        jwt=user.get("raw_token"),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Provenance service unavailable",
        )
    return ProvenanceLineageResponse(
        change_id=change_id,
        org_id=org_id,
        **{k: v for k, v in result.items() if k not in ("change_id", "org_id")},
    )


@router.get(
    "/agents/{agent_id}/lineage",
    response_model=AgentLineageResponse,
)
async def get_agent_lineage(
    agent_id: str,
    since: str = Query("90d"),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_prov_read,
):
    """Agent provenance trail across changes."""
    if _brain_flags is None or not _brain_flags.provenance:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Provenance service is not enabled",
        )
    result = await fetch_agent_lineage(
        org_id=org_id,
        agent_id=agent_id,
        since=since,
        jwt=user.get("raw_token"),
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Agent lineage service unavailable",
        )
    return AgentLineageResponse(
        agent_id=agent_id,
        org_id=org_id,
        since=since,
        **{k: v for k, v in result.items() if k not in ("agent_id", "org_id", "since")},
    )
