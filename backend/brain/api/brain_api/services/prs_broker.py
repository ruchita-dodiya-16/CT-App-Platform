from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from typing import Any, Literal, Protocol

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from brain_assembler.strategies.readiness_explain import PRSExplainOutput, TargetSurface
from brain_api.config import PRSFlags, prs_flags
from brain_api.metrics import (
    API_PRS_PRESENTATION_RENDER_LATENCY_MS,
    API_PRS_PRESENTATION_RENDER_TOTAL,
)
from brain_api.services.prs_signal_sink import PRSSignalSink, prs_signal_sink
from brain_api.services.prs_v1_shim import (
    GateRec,
    JWTClaims,
    PRSExplainResponse,
    build_explain_response,
    get_change_readiness_service,
    get_project_projection_service,
    surface_authorized,
)


class PRSPresentationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    org_id: int = Field(ge=1)
    project_id: str | None = Field(default=None, min_length=1, max_length=128)
    change_id: str | None = Field(default=None, min_length=1, max_length=128)
    snapshot_atom_id: str | None = Field(default=None, min_length=1, max_length=128)
    target_surface: TargetSurface
    requesting_actor_hash: str | None = Field(default=None, max_length=128)
    request_context: dict[str, Any] = Field(default_factory=dict, max_length=32)


class SurfaceHints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_length_chars: int
    markdown_allowed: bool
    color_tokens: dict[str, str] = Field(default_factory=dict)
    layout_hint: Literal["card", "inline", "block", "table_row"]


class DriverItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    human_label: str
    severity: Literal["critical", "high", "medium", "low", "info"]


class ImprovementItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    human_label: str


class IfMergedBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_score_now: float
    project_score_if_merged: float
    delta: float


class PRSPresentation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    headline: str
    score: int = Field(ge=0, le=100)
    band: Literal["ready", "warn", "blocked"]
    confidence: float = Field(ge=0.0, le=1.0)
    gate_recommendation: GateRec
    top_drivers: list[DriverItem] = Field(default_factory=list, max_length=5)
    improvement_actions: list[ImprovementItem] = Field(default_factory=list, max_length=5)
    if_merged: IfMergedBlock | None = None
    evidence_summary_human: str
    surface_hints: SurfaceHints


class PRSBrokerProtocol(Protocol):
    async def render(
        self,
        req: PRSPresentationRequest,
        target_surface: TargetSurface,
        *,
        explain: bool,
    ) -> PRSPresentation: ...


_SURFACE_FLAG_ATTR: dict[TargetSurface, str] = {
    "ui": "PRS_SURFACE_UI_ENABLED",
    "pr_comment": "PRS_SURFACE_PR_COMMENT_ENABLED",
    "slack": "PRS_SURFACE_SLACK_ENABLED",
    "ci_check": "PRS_SURFACE_CI_ENABLED",
    "mcp_tool": "PRS_SURFACE_MCP_ENABLED",
}


def _surface_flag(flags: PRSFlags, target_surface: TargetSurface) -> bool:
    return bool(getattr(flags, _SURFACE_FLAG_ATTR[target_surface]))


def _hash_actor(actor: str | None) -> str | None:
    if not actor:
        return None
    return hashlib.sha256(actor.encode("utf-8")).hexdigest()


def _zip_codes_to_labels(codes: list[str], labels: list[str]) -> list[tuple[str, str]]:
    return list(zip(codes, labels, strict=False)) if codes else []


def _adapt_ui(
    *,
    score: int,
    band: Literal["ready", "warn", "blocked"],
    confidence: float,
    gate_recommendation: GateRec,
    explain: PRSExplainOutput,
    explain_response: PRSExplainResponse,
    if_merged: IfMergedBlock | None,
) -> PRSPresentation:
    severity_by_code = {code: "medium" for code in explain_response.cited_reason_codes}
    driver_pairs = _zip_codes_to_labels(explain_response.cited_reason_codes, explain.top_drivers_human)
    improvement_pairs = _zip_codes_to_labels(explain_response.cited_improvement_codes, explain.improvement_actions_human)
    top_drivers = [
        DriverItem(code=code, human_label=label, severity=severity_by_code.get(code, "medium"))
        for code, label in driver_pairs
    ] or [
        DriverItem(code=item, human_label=item, severity="medium")
        for item in explain.top_drivers_human[:3]
    ]
    improvement_actions = [
        ImprovementItem(code=code, human_label=label) for code, label in improvement_pairs
    ] or [
        ImprovementItem(code=item, human_label=item)
        for item in explain.improvement_actions_human[:3]
    ]
    return PRSPresentation(
        headline=explain.headline or f"PRS {band} ({score}/100)",
        score=score,
        band=band,
        confidence=confidence,
        gate_recommendation=gate_recommendation,
        top_drivers=top_drivers,
        improvement_actions=improvement_actions,
        if_merged=if_merged,
        evidence_summary_human=explain.summary_paragraph or explain_response.summary_paragraph or "",
        surface_hints=SurfaceHints(
            max_length_chars=2000,
            markdown_allowed=True,
            color_tokens={"ready": "emerald", "warn": "amber", "blocked": "rose"},
            layout_hint="card",
        ),
    )


class PRSBroker:
    def __init__(
        self,
        *,
        claims: JWTClaims,
        flags: PRSFlags,
        sink: PRSSignalSink,
        neo_dep: Any,
        redis_dep: Any,
    ) -> None:
        self._claims = claims
        self._flags = flags
        self._sink = sink
        self._neo_dep = neo_dep
        self._redis_dep = redis_dep

    async def render(
        self,
        req: PRSPresentationRequest,
        target_surface: TargetSurface,
        *,
        explain: bool,
    ) -> PRSPresentation:
        started = time.perf_counter()
        if not self._flags.PRS_BROKER_ENABLED:
            raise HTTPException(status_code=503, detail="broker disabled")
        if not surface_authorized(self._claims, target_surface):
            raise HTTPException(status_code=403, detail="surface not authorized")
        if not _surface_flag(self._flags, target_surface):
            raise HTTPException(status_code=501, detail="surface not enabled")
        if req.change_id is None:
            raise HTTPException(status_code=400, detail="change_id is required")

        change_response = await get_change_readiness_service(
            change_id=req.change_id,
            claims=self._claims,
            neo_dep=self._neo_dep,
            redis_dep=self._redis_dep,
        )
        explain_response = await build_explain_response(
            change_response=change_response,
            target_surface=target_surface,
            flags=self._flags,
        )
        explain_out = PRSExplainOutput(
            headline=explain_response.headline,
            summary_paragraph=explain_response.summary_paragraph,
            top_drivers_human=explain_response.top_drivers_human,
            improvement_actions_human=explain_response.improvement_actions_human,
            gate_rationale_human=explain_response.gate_rationale_human,
            evidence_completeness_human=explain_response.evidence_completeness_human,
            cited_reason_codes=explain_response.cited_reason_codes,
            cited_improvement_codes=explain_response.cited_improvement_codes,
            degraded=explain_response.degraded,
        )
        if_merged_block: IfMergedBlock | None = None
        resolved_project_id = req.project_id or change_response.project_id
        if resolved_project_id:
            projection = await get_project_projection_service(
                project_id=resolved_project_id,
                change_id=req.change_id,
                claims=self._claims,
                neo_dep=self._neo_dep,
            )
            if_merged_block = IfMergedBlock(
                project_score_now=projection.project_score_now,
                project_score_if_merged=projection.project_score_if_merged,
                delta=projection.delta,
            )
        presentation = _adapt_ui(
            score=change_response.score,
            band=str(change_response.band),
            confidence=change_response.confidence,
            gate_recommendation=change_response.gate_recommendation,
            explain=explain_out,
            explain_response=explain_response,
            if_merged=if_merged_block,
        )
        await self._sink.observe(
            org_id=req.org_id,
            change_id=req.change_id,
            snapshot_atom_id=req.snapshot_atom_id or change_response.snapshot_atom_id,
            surface=target_surface,
            actor_hash=req.requesting_actor_hash or _hash_actor(self._claims.sub),
            action_taken="rendered",
            score_at_decision=change_response.score,
            project_score_at_decision=if_merged_block.project_score_now if if_merged_block else None,
            projected_score_if_merged=if_merged_block.project_score_if_merged if if_merged_block else None,
            selected_reason_codes=explain_response.cited_reason_codes,
            selected_action_codes=explain_response.cited_improvement_codes,
            payload=req.request_context,
        )
        API_PRS_PRESENTATION_RENDER_TOTAL.labels(str(req.org_id), target_surface, "ok").inc()
        API_PRS_PRESENTATION_RENDER_LATENCY_MS.labels(str(req.org_id), target_surface, "ok").observe(
            (time.perf_counter() - started) * 1000.0
        )
        return presentation


async def build_broker(
    *,
    claims: JWTClaims,
    flags: PRSFlags | None = None,
    neo_dep: Any,
    redis_dep: Any,
    sink_factory: Callable[[], Any] | None = None,
) -> PRSBroker:
    effective_flags = flags or prs_flags()
    sink = await (sink_factory() if sink_factory else prs_signal_sink(flags=effective_flags))
    return PRSBroker(
        claims=claims,
        flags=effective_flags,
        sink=sink,
        neo_dep=neo_dep,
        redis_dep=redis_dep,
    )
