from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from api.v1.routes.metrics import (
    AgentTraceReport,
    AgentTraceReportResponse,
)
from api.v1.schemas.mcp_security import (
    RecordDecisionRequest,
    RecordDecisionResponse,
    SecureDiffReviewRequest,
    SecureDiffReviewResponse,
    SecureGraphReviewRequest,
    SecureGraphReviewResponse,
    SecureIntentRequest,
    SecureIntentResponse,
    SecurePlanCheckRequest,
    SecurePlanCheckResponse,
    VerifyDependenciesRequest,
    VerifyDependenciesResponse,
)
from database.db import get_db
from database.models.governance_models import AgentTrace, HookVerdict
from services.mcp_security import (
    GraphReviewInputTooLargeError,
    record_decision,
    run_secure_diff_review,
    run_secure_graph_review,
    run_secure_intent,
    run_secure_plan_check,
)
from services.mcp_security.brain_dep_context import fetch_for_packages as fetch_brain_dep_context
from services.metrics.attribution_service import (
    AttributionValidationError,
    ingest_attribution,
)
from services.rbac import OrgMemberContext, get_current_user, require_org_permission
from services.sca import DependencyRequest, ProjectContext
from services.sca.engine import verify_dependencies as run_verify_dependencies
from services.sca.errors import SCATotalSourceFailureError
from services.sca.versioning import normalize_name

# Plan §5 — every MCP tool fork-emits a GovernanceTraceAtom on verdict
# so Brain's recurrence detector + policy enforcement see the result.
# Imports are guarded so the platform still boots when the brain bridge
# package is unavailable (Brain is a soft dependency in V1).
try:  # pragma: no cover — defensive import guard
    from services.brain_bridge import (
        fork_emit_governance_verdict as _brain_emit_verdict,
    )
    from services.brain_bridge import (
        fork_emit_raw_ide as _brain_emit_raw_ide,
    )
except Exception:  # pragma: no cover

    def _brain_emit_verdict(*_a, **_kw):  # type: ignore[no-redef]
        return None

    def _brain_emit_raw_ide(*_a, **_kw):  # type: ignore[no-redef]
        return None


_logger = logging.getLogger(__name__)
router = APIRouter(prefix="/mcp_security")

_gov_analyze = Depends(require_org_permission("governance", "analyze"))
_gov_write = Depends(require_org_permission("governance", "write"))


def _mcp_security_sca_enabled() -> bool:
    """SCA MCP/HTTP path is opt-in only (unset → disabled)."""
    return os.getenv("MCP_SECURITY_SCA_ENABLED", "").strip().lower() == "true"


def _trace_verdict(value: str) -> str:
    if value == "block":
        return HookVerdict.BLOCK.value
    if value == "warn":
        return HookVerdict.WARN.value
    return HookVerdict.ALLOW.value


def _pop_internal_meta(result: object) -> dict:
    """Strip internal, underscore-prefixed keys out of a service result dict.

    The MCP security services append a private ``_token_usage`` key (and may
    add other underscore-prefixed internals over time) onto the result dict.
    The public response models are ``extra="forbid"``, so these keys must be
    removed BEFORE ``model_validate`` or serialization raises ``extra_forbidden``
    and the route 500s even though the tool logic succeeded.

    Returns the popped ``_token_usage`` mapping (``{}`` when absent) so the
    caller can still persist token/cost/model metadata to ``agent_traces``.
    """
    if not isinstance(result, dict):
        return {}
    token_meta = result.pop("_token_usage", None) or {}
    for key in [k for k in list(result) if isinstance(k, str) and k.startswith("_")]:
        result.pop(key, None)
    return token_meta if isinstance(token_meta, dict) else {}


def _emit_governance_trace(
    *,
    tool: str,
    org_id: int | None,
    user: dict,
    verdict: str,
    summary: str,
    score: float = 0.0,
    context_id: str | None = None,
    extras: dict | None = None,
) -> None:
    """Push a GovernanceTraceAtom envelope onto Brain's ``raw.governance``.

    The bridge helper is a no-op when ``BRAIN_GOVERNANCE`` is off, so
    this is purely additive on the platform hot path. Failures are
    swallowed to honour the "Brain is best-effort" contract.
    """
    try:
        _brain_emit_verdict(
            {
                "kind": "verdict",
                "org_id": int(org_id or 0),
                "trace_id": context_id or str(uuid.uuid4()),
                "verdict": str(verdict).lower(),
                "actor": user.get("email") or user.get("id"),
                "surface": f"mcp.{tool}",
                "summary": summary[:512],
                "score": float(score or 0.0),
                "event_time": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "extras": extras or {},
            }
        )
    except Exception:  # pragma: no cover — defensive
        _logger.debug("mcp_security.fork_emit_failed tool=%s", tool, exc_info=True)


def _persist_trace(
    *,
    db: Session,
    org_id: int,
    user_id: int | None,
    tool: str,
    verdict: str,
    latency_ms: int,
    result_summary: str = "",
    payload_summary: dict | None = None,
    input_tokens: int | None = None,
    output_tokens: int | None = None,
    model_id: str | None = None,
) -> None:
    from services.metrics.model_pricing import compute_cost_usd

    estimated_cost = compute_cost_usd(model_id, input_tokens, output_tokens)

    try:
        db.add(
            AgentTrace(
                org_id=org_id,
                user_id=user_id,
                event_type="mcp_tool_call",
                agent_name=f"mcp-security/{tool}",
                verdict=verdict,
                latency_ms=latency_ms,
                payload_summary=payload_summary or {"tool": tool, "result_summary": result_summary},
                # AI Engineering Metrics: token usage from MCP security LLM calls
                model_id=model_id,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_cost_usd=estimated_cost,
            )
        )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        _logger.warning(
            "mcp_security.trace_persist_failed tool=%s org_id=%s error_class=%s",
            tool,
            org_id,
            exc.__class__.__name__,
        )


@router.post("/intent", response_model=SecureIntentResponse)
def secure_intent(
    body: SecureIntentRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
):
    started = time.perf_counter()
    org_id = ctx.org_id
    project_id = None
    _logger.info("mcp_security.intent.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user.get("id"))
    result = run_secure_intent(
        user_id=int(user["id"]),
        org_id=org_id,
        project_id=project_id,
        task=body.task,
        files_touched=body.files_touched,
        repo_signals=body.repo_signals,
    )
    # Pop internal keys (e.g. ``_token_usage``) before validating against the
    # ``extra="forbid"`` response model — otherwise we 500 on success.
    token_meta = _pop_internal_meta(result)
    try:
        response = SecureIntentResponse.model_validate(result)
    except Exception:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _persist_trace(
            db=db,
            org_id=org_id,
            user_id=user.get("id"),
            tool="intent",
            verdict=HookVerdict.ALLOW.value,
            latency_ms=latency_ms,
            result_summary="response_validation_failed",
            input_tokens=token_meta.get("input_tokens"),
            output_tokens=token_meta.get("output_tokens"),
            model_id=token_meta.get("model_id"),
        )
        raise
    latency_ms = int((time.perf_counter() - started) * 1000)
    result_summary = f"context_id={response.context_id}"
    _persist_trace(
        db=db,
        org_id=org_id,
        user_id=user.get("id"),
        tool="intent",
        verdict=HookVerdict.ALLOW.value,
        latency_ms=latency_ms,
        result_summary=result_summary,
        input_tokens=token_meta.get("input_tokens"),
        output_tokens=token_meta.get("output_tokens"),
        model_id=token_meta.get("model_id"),
    )
    _emit_governance_trace(
        tool="secure_intent",
        org_id=org_id,
        user=user,
        verdict="allow",
        summary=f"intent_classified context_id={response.context_id}",
        context_id=response.context_id,
        extras={"latency_ms": latency_ms},
    )
    _logger.info(
        "mcp_security.intent.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        result_summary,
    )
    return response


@router.post("/plan_check", response_model=SecurePlanCheckResponse)
def secure_plan_check(
    body: SecurePlanCheckRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
):
    started = time.perf_counter()
    org_id = ctx.org_id
    project_id = None
    _logger.info("mcp_security.plan_check.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user.get("id"))
    result = run_secure_plan_check(
        user_id=int(user["id"]),
        org_id=org_id,
        project_id=project_id,
        plan=body.plan,
        context_id=body.context_id,
    )
    token_meta = _pop_internal_meta(result)
    try:
        response = SecurePlanCheckResponse.model_validate(result)
    except Exception:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _persist_trace(
            db=db,
            org_id=org_id,
            user_id=user.get("id"),
            tool="plan_check",
            verdict=HookVerdict.WARN.value,
            latency_ms=latency_ms,
            result_summary="response_validation_failed",
            input_tokens=token_meta.get("input_tokens"),
            output_tokens=token_meta.get("output_tokens"),
            model_id=token_meta.get("model_id"),
        )
        raise
    latency_ms = int((time.perf_counter() - started) * 1000)
    result_summary = f"status={response.status}; missing={len(response.missing_controls)}; insecure={len(response.insecure_controls)}"
    _persist_trace(
        db=db,
        org_id=org_id,
        user_id=user.get("id"),
        tool="plan_check",
        verdict=HookVerdict.WARN.value if response.status != "complete" else HookVerdict.ALLOW.value,
        latency_ms=latency_ms,
        result_summary=result_summary,
        input_tokens=token_meta.get("input_tokens"),
        output_tokens=token_meta.get("output_tokens"),
        model_id=token_meta.get("model_id"),
    )
    plan_verdict = "allow" if response.status == "complete" else ("block" if response.status == "insecure" else "warn")
    _emit_governance_trace(
        tool="secure_plan_check",
        org_id=org_id,
        user=user,
        verdict=plan_verdict,
        summary=result_summary,
        context_id=response.context_id,
        extras={
            "missing_controls": list(response.missing_controls)[:32],
            "insecure_controls": list(response.insecure_controls)[:32],
        },
    )
    _logger.info(
        "mcp_security.plan_check.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        result_summary,
    )
    return response


@router.post("/diff_review", response_model=SecureDiffReviewResponse)
def secure_diff_review(
    body: SecureDiffReviewRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
):
    started = time.perf_counter()
    org_id = ctx.org_id
    project_id = None
    _logger.info(
        "mcp_security.diff_review.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user.get("id")
    )
    result = run_secure_diff_review(
        user_id=int(user["id"]),
        org_id=org_id,
        project_id=project_id,
        diff=body.diff,
        context_id=body.context_id,
    )
    token_meta = _pop_internal_meta(result)
    try:
        response = SecureDiffReviewResponse.model_validate(result)
    except Exception:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _persist_trace(
            db=db,
            org_id=org_id,
            user_id=user.get("id"),
            tool="diff_review",
            verdict=HookVerdict.WARN.value,
            latency_ms=latency_ms,
            result_summary="response_validation_failed",
            input_tokens=token_meta.get("input_tokens"),
            output_tokens=token_meta.get("output_tokens"),
            model_id=token_meta.get("model_id"),
        )
        raise
    latency_ms = int((time.perf_counter() - started) * 1000)
    result_summary = f"verdict={response.verdict}; findings={len(response.findings)}"
    _persist_trace(
        db=db,
        org_id=org_id,
        user_id=user.get("id"),
        tool="diff_review",
        verdict=_trace_verdict(response.verdict),
        latency_ms=latency_ms,
        result_summary=result_summary,
        input_tokens=token_meta.get("input_tokens"),
        output_tokens=token_meta.get("output_tokens"),
        model_id=token_meta.get("model_id"),
    )
    _emit_governance_trace(
        tool="secure_diff_review",
        org_id=org_id,
        user=user,
        verdict=response.verdict,
        summary=result_summary,
        context_id=response.context_id,
        extras={
            "findings_count": len(response.findings),
            "categories": list({finding.category for finding in response.findings})[:16],
        },
    )
    _logger.info(
        "mcp_security.diff_review.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        result_summary,
    )
    return response


def _graph_review_enabled() -> bool:
    return os.getenv("MCP_SECURITY_V1_ENABLED", "").strip().lower() in (
        "1",
        "true",
        "yes",
    )


@router.post("/graph_review", response_model=SecureGraphReviewResponse)
def secure_graph_review(
    body: SecureGraphReviewRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
):
    if not _graph_review_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="secure_graph_review is not enabled on this deployment",
        )
    started = time.perf_counter()
    org_id = ctx.org_id
    project_id = None
    _logger.info(
        "mcp_security.graph_review.entry org_id=%s project_id=%s user_id=%s files=%s",
        org_id,
        project_id,
        user.get("id"),
        len(body.files),
    )
    try:
        result = run_secure_graph_review(
            user_id=int(user["id"]),
            org_id=org_id,
            project_id=project_id,
            files=[entry.model_dump() for entry in body.files],
            context_id=body.context_id,
        )
    except GraphReviewInputTooLargeError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.details) from exc
    token_meta = _pop_internal_meta(result)
    try:
        response = SecureGraphReviewResponse.model_validate(result)
    except Exception:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _persist_trace(
            db=db,
            org_id=org_id,
            user_id=user.get("id"),
            tool="graph_review",
            verdict=HookVerdict.WARN.value,
            latency_ms=latency_ms,
            result_summary="response_validation_failed",
            input_tokens=token_meta.get("input_tokens"),
            output_tokens=token_meta.get("output_tokens"),
            model_id=token_meta.get("model_id"),
        )
        raise
    latency_ms = int((time.perf_counter() - started) * 1000)
    result_summary = (
        f"verdict={response.verdict}; findings={len(response.findings)}; llm_calls={response.stats.get('llm_calls', 0)}"
    )
    _persist_trace(
        db=db,
        org_id=org_id,
        user_id=user.get("id"),
        tool="graph_review",
        verdict=_trace_verdict(response.verdict),
        latency_ms=latency_ms,
        result_summary=result_summary,
        input_tokens=token_meta.get("input_tokens"),
        output_tokens=token_meta.get("output_tokens"),
        model_id=token_meta.get("model_id"),
    )
    _emit_governance_trace(
        tool="secure_graph_review",
        org_id=org_id,
        user=user,
        verdict=response.verdict,
        summary=result_summary,
        context_id=response.context_id,
        extras={
            "findings_count": len(response.findings),
            "files_indexed": int(response.stats.get("files_indexed", 0)),
        },
    )
    _logger.info(
        "mcp_security.graph_review.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        result_summary,
    )
    return response


@router.post("/decisions", response_model=RecordDecisionResponse, status_code=201)
def secure_decisions(
    body: RecordDecisionRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_write,
):
    started = time.perf_counter()
    org_id = ctx.org_id
    project_id = None
    _logger.info("mcp_security.decisions.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user.get("id"))
    result = record_decision(
        user_id=int(user["id"]),
        org_id=org_id,
        project_id=project_id,
        decision=body.decision,
        category=body.category,
        where=body.where,
        justification=body.justification,
        peril=body.peril.model_dump(),
    )
    response = RecordDecisionResponse.model_validate(result)
    latency_ms = int((time.perf_counter() - started) * 1000)
    result_summary = f"decision={body.decision}; category={body.category}"
    _persist_trace(
        db=db,
        org_id=org_id,
        user_id=user.get("id"),
        tool="decisions",
        verdict=HookVerdict.ALLOW.value,
        latency_ms=latency_ms,
        result_summary=result_summary,
    )
    # NOTE: ``decision_service.record_decision`` already fork-emits a
    # DecisionAtom AND a GovernanceTraceAtom (kind=decision + kind=verdict)
    # so the recurrence detector sees the call. We don't double-emit
    # here — the canonical decision shape lives in the service layer
    # because that's where the record_id is minted.
    _logger.info(
        "mcp_security.decisions.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        result_summary,
    )
    return response


def _verify_dependencies_payload_summary(
    *,
    body: VerifyDependenciesRequest,
    result: VerifyDependenciesResponse,
    latency_ms: int,
    source_failures: list[dict],
) -> dict:
    reason_codes: list[str] = []
    for package in result.blocked_packages + result.risky_packages:
        for code in package.reason_codes:
            if code not in reason_codes:
                reason_codes.append(code)
    packages = []
    for package in body.packages:
        if package.ecosystem in {"npm", "pypi"}:
            packages.append(f"{package.ecosystem}:{normalize_name(ecosystem=package.ecosystem, name=package.name)}")
        else:
            packages.append(f"{package.ecosystem}:{package.name}")
    return {
        "tool": "verify_dependencies",
        "package_count": len(body.packages),
        "blocked_count": len(result.blocked_packages),
        "risky_count": len(result.risky_packages),
        "verdict": result.verdict,
        "latency_ms": latency_ms,
        "reason_codes": reason_codes[:16],
        "source_failures": source_failures,
        "packages": packages,
    }


@router.post("/verify_dependencies", response_model=VerifyDependenciesResponse)
def verify_dependencies(
    body: VerifyDependenciesRequest,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
    ctx: OrgMemberContext = _gov_analyze,
):
    if not _mcp_security_sca_enabled():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="verify_dependencies is disabled (set MCP_SECURITY_SCA_ENABLED=true on the backend)",
        )
    started = time.perf_counter()
    org_id = ctx.org_id
    project_context = body.project_context
    if body.source != "mcp":
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="source must be 'mcp'")
    _logger.info(
        "mcp_security.verify_dependencies.entry source=%s org_id=%s user_id=%s package_count=%s package_manager=%s repo=%s branch=%s",
        body.source,
        org_id,
        user.get("id"),
        len(body.packages),
        body.package_manager,
        project_context.repo_full_name if project_context else "",
        project_context.branch if project_context else "",
    )
    try:
        engine_result = run_verify_dependencies(
            org_id=org_id,
            user_id=int(user["id"]) if user.get("id") is not None else None,
            source="mcp",
            install_command=body.install_command,
            package_manager=body.package_manager,
            packages=[DependencyRequest.model_validate(package.model_dump()) for package in body.packages],
            project_context=ProjectContext.model_validate(project_context.model_dump()) if project_context else None,
        )
    except SCATotalSourceFailureError as exc:
        latency_ms = int((time.perf_counter() - started) * 1000)
        _logger.info(
            "mcp_security.verify_dependencies.exit source=%s org_id=%s verdict=%s blocked_count=%s risky_count=%s latency_ms=%s reason_codes=%s data_source_failures=%s",
            body.source,
            org_id,
            "block",
            0,
            0,
            latency_ms,
            "",
            '[{"source":"all","error_class":"SCATotalSourceFailureError"}]',
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="verify_dependencies upstream sources failed",
        ) from exc
    base_response = VerifyDependenciesResponse.model_validate(engine_result.model_dump())
    # Plan §5 — augment the route response with Brain-fed per-package
    # context (ExternalIntelAtom / KnownExploitedAtom / ExploitabilityAtom
    # / LicenseAtom / SbomAtom plus org-specific DecisionAtom hits). The
    # helper is best-effort and adds at most ~1.5s when Brain is on.
    package_keys = [
        f"{pkg.ecosystem}:{normalize_name(ecosystem=pkg.ecosystem, name=pkg.name)}"
        if pkg.ecosystem in {"npm", "pypi"}
        else f"{pkg.ecosystem}:{pkg.name}"
        for pkg in body.packages
    ]
    brain_summary = fetch_brain_dep_context(
        org_id=org_id,
        repo=project_context.repo_full_name if project_context else None,
        package_keys=package_keys,
        user_id=int(user["id"]) if user.get("id") is not None else None,
    )
    response = base_response.model_copy(update={"brain_context": brain_summary})

    latency_ms = int((time.perf_counter() - started) * 1000)
    payload_summary = _verify_dependencies_payload_summary(
        body=body,
        result=response,
        latency_ms=latency_ms,
        source_failures=engine_result._source_failures,
    )
    _persist_trace(
        db=db,
        org_id=org_id,
        user_id=user.get("id"),
        tool="verify_dependencies",
        verdict=_trace_verdict(response.verdict),
        latency_ms=latency_ms,
        payload_summary=payload_summary,
    )
    _emit_governance_trace(
        tool="verify_dependencies",
        org_id=org_id,
        user=user,
        verdict=response.verdict,
        summary=(
            f"verdict={response.verdict}; blocked={len(response.blocked_packages)}; "
            f"risky={len(response.risky_packages)}"
        ),
        extras={
            "package_count": len(body.packages),
            "package_manager": body.package_manager,
            "reason_codes": payload_summary["reason_codes"][:16],
            "brain_items_count": int(brain_summary.get("items_count") or 0),
        },
    )
    _logger.info(
        "mcp_security.verify_dependencies.exit source=%s org_id=%s verdict=%s blocked_count=%s risky_count=%s latency_ms=%s reason_codes=%s data_source_failures=%s",
        body.source,
        org_id,
        response.verdict,
        len(response.blocked_packages),
        len(response.risky_packages),
        latency_ms,
        ",".join(payload_summary["reason_codes"]),
        json.dumps(payload_summary["source_failures"], sort_keys=True),
    )
    return response


# ---------------------------------------------------------------------------
# Agent Decision Trail — Layer 4: report_agent_trace MCP tool
# ---------------------------------------------------------------------------


@router.post(
    "/report_agent_trace",
    response_model=AgentTraceReportResponse,
    status_code=status.HTTP_201_CREATED,
    summary="MCP tool: report line-level AI attribution after a commit.",
    tags=["MCP Security"],
)
def report_agent_trace(
    body: AgentTraceReport,
    db: Session = Depends(get_db),
    user: dict = Depends(get_current_user),
) -> AgentTraceReportResponse:
    """MCP-accessible tool that ingests AI attribution for a committed file set.

    When the IDE agent completes file edits that are committed, it calls this
    tool with the attribution payload.  All business logic is handled by
    ``services.metrics.attribution_service.ingest_attribution`` — this endpoint
    only resolves auth context and marshals the response.

    This activates the CodeAttribution table for line-level AI ratio reports
    and code survival analysis (Phase 3).
    """
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No organisation associated with this token.",
        )
    user_id_raw = user.get("user_id") or user.get("id")

    try:
        inserted = ingest_attribution(
            db=db,
            org_id=int(org_id),
            user_id=int(user_id_raw) if user_id_raw else None,
            conversation_id=body.conversation_id,
            repo_name=body.repo_name,
            commit_sha=body.commit_sha,
            pr_number=body.pr_number,
            files=[f.model_dump() for f in body.files],
        )
        db.commit()
    except AttributionValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        _logger.error(
            "report_agent_trace: org=%s error=%s",
            org_id,
            exc,
        )
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist attribution data.",
        ) from exc

    # Plan §5 — close the loop between commit attribution and the AI
    # Trust Score by fork-emitting the attribution onto Brain. The
    # ``raw.ide`` envelope becomes IdePromptAtom / AgentAtom inside
    # Brain; ``raw.governance`` carries the post-attribution verdict so
    # the governance recurrence detector sees every AI-attributed
    # commit.
    try:
        files_payload = []
        for f in body.files:
            entry = f.model_dump()
            # Only keep small, content-free fields — never forward
            # source code from the IDE through fork-emit.
            files_payload.append(
                {
                    "file_path": entry.get("file_path"),
                    "start_line": entry.get("start_line"),
                    "end_line": entry.get("end_line"),
                    "contributor_type": entry.get("contributor_type"),
                    "model_id": entry.get("model_id"),
                    "content_hash": entry.get("content_hash"),
                }
            )
        _brain_emit_raw_ide(
            {
                "kind": "agent_trace",
                "org_id": int(org_id),
                "user_id": int(user_id_raw) if user_id_raw else None,
                "conversation_id": body.conversation_id,
                "repo_name": body.repo_name,
                "commit_sha": body.commit_sha,
                "pr_number": body.pr_number,
                "files": files_payload,
                "inserted": int(inserted),
                "event_time": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            }
        )
    except Exception:  # pragma: no cover — best-effort emit
        _logger.debug("mcp_security.report_agent_trace.fork_emit_failed", exc_info=True)

    _emit_governance_trace(
        tool="report_agent_trace",
        org_id=int(org_id),
        user=user,
        verdict="allow",
        summary=(f"attributed={inserted}; repo={body.repo_name or '?'}; commit={(body.commit_sha or '?')[:8]}"),
        context_id=body.conversation_id,
        extras={
            "pr_number": body.pr_number,
            "file_count": len(body.files or []),
        },
    )

    return AgentTraceReportResponse(
        ok=True,
        inserted=inserted,
        conversation_id=body.conversation_id,
    )
