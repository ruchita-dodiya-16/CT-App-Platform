"""POST /prewarm/pr/{pr_id} — called by webhooks.

Schedules an assembler prewarm task via the bus (the assembler subscribes to
`atoms.prewarm` and builds + caches `pr_review` AND `change_view` bundles).
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, status
from pydantic import BaseModel, Field

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.redpanda_client import redpanda_producer

router = APIRouter(prefix="/prewarm", tags=["prewarm"])


class PrewarmBody(BaseModel):
    org_id: int = Field(..., ge=1)
    repo: str
    change_id: str | None = None


@router.post("/pr/{pr_id}", status_code=status.HTTP_202_ACCEPTED)
async def prewarm_pr(
    pr_id: Annotated[int, Path(ge=1)],
    body: PrewarmBody,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, body.org_id)
    require_access(claims, "governance", "read")
    payload = {
        "kind": "pr_open",
        "org_id": org_id,
        "repo": body.repo,
        "pr_id": pr_id,
        "change_id": body.change_id,
    }
    producer = await redpanda_producer()
    await producer.emit(topic="brain.prewarm", payload=payload, key=org_id)
    return {"accepted": True, "pr_id": pr_id, "change_id": body.change_id}
