"""POST /changes/{id}/verify — addendum §1 + provenance support.

Rate-limited per (org_id, agent_id) via Redis sliding window.
Delegates to assembler `agent_verify` strategy (deterministic by default;
LLM narrative behind ?explain=true).

Enhanced to accept an optional ``provenance`` block in the request body,
return ``chain_hash`` from the audit log, and include
``compliance_controls_satisfied``.
"""

from __future__ import annotations

import time
from typing import Annotated, Any, Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from brain_api.auth.jwt import JWTClaims
from brain_api.dependencies.auth import get_jwt_claims, require_org_access
from brain_api.config import get_settings
from brain_api.governance.audit import audit_writer
from brain_api.metrics import VERIFY_LATENCY, VERIFY_VERDICT
from brain_api.redis_client import redis_client

router = APIRouter(tags=["verify"])


class AgentInfo(BaseModel):
    id: str
    kind: Literal["cursor", "claude_code", "antigravity", "custom"] = "custom"
    version: str | None = None
    prompt_version: str | None = None
    human_in_the_loop: bool = False


class ProposedAction(BaseModel):
    kind: Literal[
        "code_edit", "shell_command", "pr_merge", "deploy", "policy_write", "custom"
    ] = "code_edit"
    summary: str
    diff_unified: str | None = None
    files: list[str] = Field(default_factory=list)
    commands: list[str] = Field(default_factory=list)
    target_env: Literal["prod", "staging", None] = None
    evidence: str | None = None


class ProvenanceBlock(BaseModel):
    """Optional provenance metadata attached to a verify request."""

    trigger: Literal[
        "ide_hook", "pr_event", "ci_pipeline", "slack_command",
        "scheduled", "human_request", "agent_chain",
    ] = "pr_event"
    trigger_ref: str | None = None
    prompt_template_version: str | None = None
    model_id: str | None = None
    oversight_model: Literal[
        "human_in_the_loop", "human_on_the_loop",
        "human_in_command", "autonomous",
    ] = "autonomous"


class VerifyRequest(BaseModel):
    agent: AgentInfo
    proposed_action: ProposedAction
    provenance: ProvenanceBlock | None = None


async def _rate_limit(org_id: int, agent_id: str, per_min: int) -> None:
    redis = await redis_client()
    bucket = f"verify_rate:{org_id}:{agent_id}:{int(time.time() // 60)}"
    n = await redis.client.incr(redis._ns(bucket))  # noqa: SLF001
    if n == 1:
        await redis.client.expire(redis._ns(bucket), 70)  # noqa: SLF001
    if n > per_min:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "verify rate limit exceeded"
        )


@router.post("/changes/{change_id}/verify")
async def verify_change(
    change_id: Annotated[str, Path(min_length=1)],
    body: VerifyRequest,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
    explain: Annotated[bool, Query()] = False,
) -> dict[str, Any]:
    org_id = require_org_access(claims, claims.org_id)
    settings = get_settings()
    await _rate_limit(org_id, body.agent.id, settings.BRAIN_VERIFY_RATE_PER_MIN)

    timeout = 2.0 if explain else 0.5  # latency budgets per addendum §1.2
    inputs: dict[str, Any] = {
        "change_id": change_id,
        "agent": body.agent.model_dump(),
        "proposed_action": body.proposed_action.model_dump(),
        "explain": explain,
    }
    if body.provenance is not None:
        inputs["provenance"] = body.provenance.model_dump()

    payload = {
        "org_id": org_id,
        "strategy": "agent_verify",
        "actor": claims.sub,
        "inputs": inputs,
    }

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout) as http:
            resp = await http.post(
                f"{settings.BRAIN_ASSEMBLER_URL}/assemble", json=payload
            )
            resp.raise_for_status()
            result = resp.json()
    except httpx.TimeoutException:
        raise HTTPException(504, "verify timeout") from None

    elapsed = time.perf_counter() - t0
    VERIFY_LATENCY.labels(explain=str(explain).lower()).observe(elapsed)
    verdict = result.get("verdict", "warn")
    VERIFY_VERDICT.labels(verdict=verdict).inc()

    aw = await audit_writer()
    chain_hash = await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface=f"POST /v1/changes/{change_id}/verify",
        payload={
            "change_id": change_id,
            "agent_id": body.agent.id,
            "verdict": verdict,
            "score": result.get("score"),
        },
        request_id=claims.request_id,
    )

    result["chain_hash"] = chain_hash
    if "compliance_controls_satisfied" not in result:
        result["compliance_controls_satisfied"] = result.get(
            "extras", {}
        ).get("compliance_controls_satisfied", [])
    return result
