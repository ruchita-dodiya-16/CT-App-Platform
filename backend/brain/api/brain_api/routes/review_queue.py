"""Review queue — human triage of uncertainty-sampled atoms (postgres-brain)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.audit import audit_writer

router = APIRouter(prefix="/review-queue", tags=["review-queue"])


@router.get("")
async def list_review_queue(
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    org_id: Annotated[int | None, Query()] = None,
    status_filter: Annotated[str, Query(alias="status")] = "pending",
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict[str, Any]:
    oid = require_org_access(claims, org_id if org_id is not None else claims.org_id)
    require_access(claims, "governance", "read")
    aw = await audit_writer()
    rows = await aw.pool.fetch(
        """
        SELECT atom_id, org_id, atom_type, confidence, summary, change_id,
               queued_at, status, reviewer, decided_at
        FROM review_queue
        WHERE org_id = $1 AND status = $2
        ORDER BY queued_at DESC NULLS LAST, surfaced_at DESC
        LIMIT $3
        """,
        oid,
        status_filter,
        limit,
    )
    items = [dict(r) for r in rows]
    return {"items": items, "count": len(items)}


class DecideBody(BaseModel):
    org_id: int = Field(..., ge=1)
    status: str = Field(..., min_length=1)
    reviewer: str = Field(..., min_length=1)


@router.post("/{atom_id}/decide")
async def decide_review_queue(
    atom_id: Annotated[str, Path(min_length=1)],
    body: DecideBody,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    require_org_access(claims, body.org_id)
    require_access(claims, "governance", "analyze")
    aw = await audit_writer()
    res = await aw.pool.execute(
        """
        UPDATE review_queue
        SET status = $3,
            reviewer = $4,
            decided_at = now(),
            triaged_at = now(),
            triaged_by = $4
        WHERE atom_id = $1 AND org_id = $2
        """,
        atom_id,
        body.org_id,
        body.status,
        body.reviewer,
    )
    if not res.endswith("UPDATE 1"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "queue row not found")
    return {"updated": True, "atom_id": atom_id, "status": body.status}
