"""Readiness preview strategy."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, ConfigDict, Field

from brain_assembler.clients import Neo4j, Redis, neo4j, redis_
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from linkers.readiness_scorer import compute_for_change


class AgentInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["cursor", "claude_code", "antigravity", "custom", "human"] = "custom"
    version: str | None = None
    prompt_version: str | None = None
    human_in_the_loop: bool = False


class ProposedAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["code_edit", "shell_command", "pr_merge", "deploy", "policy_write", "custom"] = "code_edit"
    summary: str
    diff_unified: str | None = None
    files: list[str] = Field(default_factory=list)
    commands: list[str] = Field(default_factory=list)
    target_env: Literal["prod", "staging"] | None = None
    evidence: str | None = None


class ReadinessPreviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int
    change_id: str
    agent: AgentInfo
    proposed_action: ProposedAction
    idempotency_key: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


def _preview_cache_key(inp: ReadinessPreviewInput) -> str:
    body = inp.proposed_action.model_dump(mode="json")
    digest = hashlib.sha256(
        json.dumps(
            {
                "agent_id": inp.agent.id,
                "agent_kind": inp.agent.kind,
                "proposed_action": body,
            },
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    ).hexdigest()
    return inp.idempotency_key or digest


async def run(
    inp: ReadinessPreviewInput,
    *,
    neo_client: Neo4j | None = None,
    redis_client: Redis | None = None,
    now_fn: Callable[[], datetime] | None = None,
    timeout_ms: int = 600,
) -> ReadinessSnapshotPayload:
    _ = timeout_ms
    neo_instance = neo_client or await neo4j()
    redis_instance = redis_client or await redis_()
    cache_key = f"readiness_preview:{inp.org_id}:{inp.change_id}:{_preview_cache_key(inp)}"
    cached = await redis_instance.client.get(cache_key)
    if cached:
        return ReadinessSnapshotPayload.model_validate_json(cached)

    result = await compute_for_change(
        inp.change_id,
        inp.org_id,
        now_fn=now_fn,
        neo_client=neo_instance,
    )
    computed_at = (now_fn or _now)()
    payload = ReadinessSnapshotPayload(
        score=result.score,
        score_unit=result.score_unit,
        band=result.band,
        confidence=result.confidence,
        components=result.components.model_dump(exclude={"sample_sizes"}, mode="json"),
        weights=result.weights,
        weights_version=result.weights_version,
        sample_sizes=result.components.sample_sizes,
        freshness=result.freshness,
        presence=result.presence,
        missing_signals=result.missing_signals,
        reasons=result.reasons,
        contradictions=result.contradictions,
        precedents=[],
        evidence_atom_ids=result.evidence_atom_ids,
        triggering_atom_id=None,
        triggering_event_kind="preview",
        supersedes=None,
        degraded=result.degraded,
        degraded_reason=result.missing_signals[0] if result.missing_signals else None,
        narrative=None,
        compute_latency_ms=result.compute_latency_ms,
        computed_at=computed_at,
        snapshot_atom_id=None,
    )
    await redis_instance.client.set(
        cache_key,
        payload.model_dump_json(),
        ex=600,
    )
    return payload


async def build(req: Any) -> dict[str, Any]:
    inp = ReadinessPreviewInput(
        org_id=req.org_id,
        change_id=req.inputs["change_id"],
        agent=req.inputs["agent"],
        proposed_action=req.inputs["proposed_action"],
        idempotency_key=req.inputs.get("idempotency_key"),
    )
    return (await run(inp)).model_dump(mode="json")
