"""``/v1/brain/*`` Platform proxy for direct Brain access tools.

Plan §5 — the five ``brain.*`` MCP gateway tools used to call Brain
directly (``brainFetch.ts``). That violated the Phase-H "no direct
Brain access" principle because it bypassed Platform-side RBAC and the
``org_id`` enforcement the rest of the surface relies on.

This module gives the MCP gateway a Platform-hosted seam:

* ``POST /v1/brain/query`` — restricted-Cypher style query passthrough.
* ``POST /v1/brain/context`` — assembler bundle assembly.
* ``POST /v1/brain/atoms`` — list atoms with filters.
* ``POST /v1/brain/changes/{change_id}/timeline`` — full Change timeline.
* ``POST /v1/brain/changes/{change_id}/verify`` — verify proposed action.

Every route:

* Enforces the caller's ``org_id`` from the auth context. The MCP
  gateway used to mint its own admin JWT and pass an arbitrary
  ``org_id`` in the body; we now ignore any body-level ``org_id`` and
  pin the request to the authenticated org.
* Honours the standard ``BRAIN_ENABLED`` / ``BRAIN_*`` flag gate.
* Uses the signed Brain AccessContext stamped by Platform so Brain can
  defensively enforce org, repo, channel, and permission scopes.
* Returns 503 when Brain is disabled / unreachable; the MCP tool then
  surfaces a friendly "Brain unavailable" message to the agent.

This route is intentionally a thin transport — no Pydantic validation
on the body beyond the ``BaseModel`` envelope to keep parity with the
Brain endpoints the gateway already targets.

We do NOT add ``repo_scopes`` enforcement here. The repo-RBAC agent
owns that work (plan §4.4); once it lands it will plug in via the
existing :func:`services.rbac.require_repo_access` dependency.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from services.rbac import get_current_user, require_org_permission

try:  # pragma: no cover — defensive import guard
    from services.brain_bridge import flags as _brain_flags
    from services.brain_bridge.client import BrainAccessContext, bridge_brain_api
except Exception:  # pragma: no cover
    _brain_flags = None  # type: ignore[assignment]
    BrainAccessContext = None  # type: ignore[assignment]
    bridge_brain_api = None  # type: ignore[assignment]


_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/brain")

_brain_read = Depends(require_org_permission("governance", "read"))
_brain_analyze = Depends(require_org_permission("governance", "analyze"))

_DEFAULT_TIMEOUT_S = 5.0


def _require_org_id(user: dict = Depends(get_current_user)) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is not associated with an organisation",
        )
    return int(org_id)


def _flag_on(name: str) -> bool:
    """Soft flag check that tolerates the bridge being absent."""
    if _brain_flags is None:
        return False
    value = getattr(_brain_flags, name, None)
    if value is None:
        # Fall back to ``enabled`` — if the bridge has flags at all the
        # global gate is the safe minimum.
        return bool(getattr(_brain_flags, "enabled", False))
    return bool(value)


def _brain_base_url() -> str:
    return os.getenv("BRAIN_API_URL", "http://brain-api:8080").rstrip("/")


async def _proxy(
    *,
    user: dict,
    method: str,
    path: str,
    body: Optional[dict[str, Any]] = None,
    params: Optional[dict[str, Any]] = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Send a Brain-bound request stamped with the Platform AccessContext.

    Any body-level ``org_id`` is overwritten so the gateway cannot pass
    a different tenant id. Brain still enforces its own RBAC, but we
    refuse to forward a mismatched value.
    """
    org_id = _require_org_id(user)
    if BrainAccessContext is None or bridge_brain_api is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Brain bridge unavailable")
    access_context = BrainAccessContext.for_user(user)

    payload: Optional[dict[str, Any]] = None
    if body is not None:
        payload = dict(body)
        payload["org_id"] = org_id

    try:
        client = bridge_brain_api()
        if method.upper() == "GET":
            merged_params = dict(params or {})
            merged_params["org_id"] = org_id
            result = await client.get(
                path,
                params=merged_params,
                access_context=access_context,
                return_error=True,
            )
        else:
            result = await client.post(
                path,
                payload or {},
                access_context=access_context,
                timeout_s=timeout_s,
            )
    except Exception as exc:
        _logger.info(
            "brain_proxy.upstream_failed method=%s path=%s err=%s",
            method,
            path,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "brain_unavailable",
                "feature": "brain_proxy",
                "message": f"Upstream Brain call failed: {type(exc).__name__}",
            },
        ) from exc

    if result is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Brain unavailable")
    if isinstance(result, dict) and result.get("_brain_error"):
        raise HTTPException(status_code=int(result.get("_status") or 502), detail=result.get("_body"))
    return result


# ---------------------------------------------------------------------------
# Request schemas — kept minimal; the gateway is the only caller and the
# Brain side does its own contract validation.
# ---------------------------------------------------------------------------


class BrainProxyQueryBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    cypher_safe: str = Field(..., min_length=1, max_length=8000)
    params: Optional[dict[str, Any]] = None
    limit: Optional[int] = Field(default=None, ge=1, le=500)


class BrainProxyContextBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    strategy: str = Field(..., min_length=1, max_length=64)
    pr_id: Optional[str] = None
    change_id: Optional[str] = None
    inputs: Optional[dict[str, Any]] = None
    budget_tokens: Optional[int] = Field(default=None, ge=1, le=32000)


class BrainProxyAtomsBody(BaseModel):
    """Plan §5 routes ``brain.atoms.list`` through ``POST`` for parity.

    Direct Brain has ``GET /v1/atoms`` with query-string filters. We
    accept the same filters as a JSON body so the gateway can call us
    with a single HTTP shape.
    """

    model_config = ConfigDict(extra="allow")

    type: Optional[str] = Field(default=None, max_length=64)
    change_id: Optional[str] = None
    since: Optional[str] = None
    limit: Optional[int] = Field(default=None, ge=1, le=500)
    cursor: Optional[str] = None


class BrainProxyVerifyBody(BaseModel):
    model_config = ConfigDict(extra="allow")

    action: dict[str, Any]
    explain: Optional[bool] = False


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/query")
async def brain_query(
    body: BrainProxyQueryBody,
    user: dict = Depends(get_current_user),
    _ctx=_brain_read,
) -> dict[str, Any]:
    if not _flag_on("enabled"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "feature_disabled", "feature": "brain_proxy"},
        )
    return await _proxy(
        user=user,
        method="POST",
        path="/v1/query",
        body=body.model_dump(exclude_none=True),
    )


@router.post("/context")
async def brain_context(
    body: BrainProxyContextBody,
    user: dict = Depends(get_current_user),
    _ctx=_brain_analyze,
) -> dict[str, Any]:
    if not _flag_on("enabled"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "feature_disabled", "feature": "brain_proxy"},
        )
    return await _proxy(
        user=user,
        method="POST",
        path="/v1/context",
        body=body.model_dump(exclude_none=True),
    )


@router.post("/atoms")
async def brain_atoms(
    body: BrainProxyAtomsBody,
    user: dict = Depends(get_current_user),
    _ctx=_brain_read,
) -> dict[str, Any]:
    if not _flag_on("enabled"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "feature_disabled", "feature": "brain_proxy"},
        )
    params = body.model_dump(exclude_none=True)
    return await _proxy(
        user=user,
        method="GET",
        path="/v1/atoms",
        params=params,
    )


@router.post("/changes/{change_id}/timeline")
async def brain_change_timeline(
    change_id: str,
    user: dict = Depends(get_current_user),
    _ctx=_brain_read,
) -> dict[str, Any]:
    if not _flag_on("provenance"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "feature_disabled", "feature": "brain_proxy"},
        )
    return await _proxy(
        user=user,
        method="GET",
        path=f"/v1/changes/{change_id}/timeline",
    )


@router.post("/changes/{change_id}/verify")
async def brain_change_verify(
    change_id: str,
    body: BrainProxyVerifyBody,
    user: dict = Depends(get_current_user),
    _ctx=_brain_analyze,
) -> dict[str, Any]:
    if not _flag_on("verify_agent"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "feature_disabled", "feature": "brain_proxy"},
        )
    qs = "?explain=true" if body.explain else ""
    raw_kind = str(body.action.get("kind") or "custom")
    action_kind = raw_kind if raw_kind in {
        "code_edit",
        "shell_command",
        "pr_merge",
        "deploy",
        "policy_write",
        "custom",
    } else "custom"
    agent = {
        "id": str(body.action.get("agent_id") or body.action.get("agent") or "mcp-agent"),
        "kind": "cursor" if "cursor" in str(body.action.get("agent_id") or "").lower() else "custom",
    }
    proposed_action = dict(body.action)
    proposed_action["kind"] = action_kind
    if raw_kind != action_kind:
        evidence = str(proposed_action.get("evidence") or "")
        proposed_action["evidence"] = (
            f"Original MCP action kind: {raw_kind}. {evidence}".strip()
        )
    return await _proxy(
        user=user,
        method="POST",
        path=f"/v1/changes/{change_id}/verify{qs}",
        body={
            "agent": agent,
            "proposed_action": proposed_action,
        },
    )
