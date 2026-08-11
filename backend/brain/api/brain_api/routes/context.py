"""POST /context — delegates to assembler over HTTP."""

from __future__ import annotations

from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.config import get_settings
from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.logging_config import get_logger

router = APIRouter(prefix="/context", tags=["context"])
_log = get_logger(__name__)

Strategy = Literal[
    "pr_review",
    "ide_guidance",
    "phase3_drift",
    "governance",
    "slack_qa",
    "change_view",
    "agent_verify",
    "ship_now",
    "design_history",
    "incident_response",
    "expert_finder",
    "org_context",
    "pr_value",
]


class ContextRequest(BaseModel):
    org_id: int = Field(..., ge=1)
    strategy: Strategy
    inputs: dict[str, Any] = Field(default_factory=dict)
    timeout_ms: int | None = None
    streaming: bool = False

    # Convenience top-level fields — merged into ``inputs`` before forwarding
    # so callers don't have to nest common strategy keys.
    change_id: str | None = None
    pr_id: str | None = None
    query: str | None = None


@router.post("")
async def context(
    body: ContextRequest,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, body.org_id)
    require_access(claims, "governance", "read")
    settings = get_settings()
    payload = {**body.model_dump(), "org_id": org_id, "actor": claims.sub}

    # Merge top-level convenience fields into inputs so callers can use
    # either {"inputs": {"change_id": "…"}} or {"change_id": "…"}.
    _convenience_keys = ("change_id", "pr_id", "query")
    for key in _convenience_keys:
        val = payload.pop(key, None)
        if val and key not in payload["inputs"]:
            payload["inputs"][key] = val

    _STRATEGY_TIMEOUTS: dict[str, int] = {
        "slack_qa": 60000,
        "agent_verify": 60000,
    }
    default_ms = _STRATEGY_TIMEOUTS.get(body.strategy, 5000)
    timeout = (body.timeout_ms or default_ms) / 1000.0
    url = f"{settings.BRAIN_ASSEMBLER_URL}/assemble"
    try:
        async with httpx.AsyncClient(timeout=timeout) as http:
            resp = await http.post(url, json=payload)
            resp.raise_for_status()
            return resp.json()
    except httpx.TimeoutException:
        _log.warning("context.assembler_timeout", strategy=body.strategy, org_id=org_id)
        raise HTTPException(status.HTTP_504_GATEWAY_TIMEOUT, "assembler timeout") from None
    except httpx.HTTPStatusError as exc:
        _log.error(
            "context.assembler_http_error",
            strategy=body.strategy,
            status=exc.response.status_code,
        )
        raise HTTPException(exc.response.status_code, exc.response.text) from None
