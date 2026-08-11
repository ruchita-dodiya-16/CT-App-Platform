"""
Governance API routes.

All data access goes through ``GovernanceDataManager``.
PolicyEngine handles only evaluation logic.
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    status,
)
from pydantic import BaseModel
from sqlalchemy.orm import Session

from api.v1.schemas.governance import (
    AgentIntelligence,
    AgentTraceListResponse,
    AgentTraceResponse,
    AnalyzePayload,
    AnalyzeResponse,
    AuditAnalyticsResponse,
    COGSReport,
    GovernanceConfigResponse,
    GovernanceConfigUpdate,
    HandshakeRequest,
    HandshakeResponse,
    HandshakeStatus,
    PolicyCreate,
    PolicyResponse,
    PolicyUpdate,
)
from api.v1.schemas.governance import (
    PolicyViolation as PolicyViolationSchema,
)
from database.db import get_db
from database.models.governance_models import (
    AgentTrace,
    GovernanceConfig,
    GovernancePolicy,
    HookVerdict,
    PolicyMode,
)
from services.governance.data_manager import (
    GovernanceDataManager as Mgr,
)
from services.governance.ide_config import (
    IDEConfigService,
)
from services.governance.masking import PrivacyMasker
from services.governance.policy_engine import (
    PolicyEngine,
)

# ── Brain bridge (additive; flag-gated in `flags`) ──
try:
    from services.brain_bridge import (
        flags as _brain_flags,
    )
    from services.brain_bridge import (
        fork_emit_governance_verdict as _brain_emit_verdict,
    )
    from services.brain_bridge import (
        fork_emit_policy_atom as _brain_emit_policy,
    )
    from services.brain_bridge import (
        fork_emit_raw_ide as _brain_emit_raw_ide,
    )
except Exception:  # pragma: no cover - brain not installed
    _brain_flags = None  # type: ignore[assignment]

    def _brain_emit_raw_ide(*_a, **_kw):  # type: ignore[no-redef]
        return None

    def _brain_emit_verdict(*_a, **_kw):  # type: ignore[no-redef]
        return None

    def _brain_emit_policy(*_a, **_kw):  # type: ignore[no-redef]
        return None


from services.brain_bus import emit_raw
from services.governance.telemetry import (
    TelemetryService,
)
from services.rbac import get_current_user, require_org_permission

_logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1/governance")

_masker = PrivacyMasker()


# ── Auth dependencies ────────────────────────────────


def _require_org_id(
    user: dict = Depends(get_current_user),
) -> int:
    org_id = user.get("org_id")
    if not org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=("User is not associated with an organisation"),
        )
    return int(org_id)


_gov_read = Depends(require_org_permission("governance", "read"))
_gov_write = Depends(require_org_permission("governance", "write"))
_gov_analyze = Depends(require_org_permission("governance", "analyze"))
_gov_delete = Depends(require_org_permission("governance", "delete"))


# ── Handshake ───────────────────────────────────────


@router.post(
    "/hooks/handshake",
    response_model=HandshakeResponse,
)
def handshake(
    body: HandshakeRequest,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
):
    """Governance status check for sidecar.

    Auto-creates a default config row for new orgs so governance
    is always ACTIVE — sidecar hooks should never be bypassed.
    """
    config = Mgr.get_config(db, org_id)
    return HandshakeResponse(
        status=HandshakeStatus.ACTIVE,
        org_id=org_id,
        mode=PolicyMode(config["default_mode"]),
        fail_open=config["fail_open"],
        message="Governance active",
    )


# ── Policy Analysis ────────────────────────────────

# ── Hook Event Classification ──────────────────────────────────────
#
# Events are classified into three groups:
#
# 1. BEFORE_SUBMIT: prompt-level events that get full LLM pre-generation
#    intelligence (guidance, enrichment). Both Cursor and Claude Code
#    prompt-submission events.
#
# 2. AFTER_CODE: code-level events that get full LLM post-generation
#    intelligence (validation, violation detection). File edits and
#    tool use results.
#
# 3. ALL OTHER EVENTS (beforeShellExecution, beforeMCPExecution,
#    beforeReadFile, afterShellExecution, etc.): These go through the
#    admin blocklist check ONLY — no LLM intelligence. The blocklist
#    provides immediate BLOCK/ALLOW decisions for emergency overrides.
#    The AI agent is not invoked for these events.

_BEFORE_SUBMIT_EVENTS = {"beforeSubmitPrompt", "UserPromptSubmit"}
_AFTER_CODE_EVENTS = {
    "afterFileEdit",
    "afterAgentResponse",
    "afterAgentThought",
    "PostToolUse",
    "PostToolUseFailure",
}


@router.post(
    "/policies/analyze",
    response_model=AnalyzeResponse,
)
def analyze_payload(
    body: AnalyzePayload,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_gov_analyze,
):
    """Evaluate agent payload using LLM-powered intelligence.

    Decision hierarchy:
    0. Server-side usage limit check — 429 if exceeded.
    1. Admin-configured policies (PolicyEngine / regex) enforce
       hard organizational rules. If an *enforce*-mode policy
       fires → verdict is BLOCK regardless of agent output.
    2. LLM agent intelligence is the **primary** reasoning layer:
       - ``beforeSubmitPrompt``: intent analysis + guidance
       - ``afterFileEdit`` / ``PostToolUse``: rule validation
       Agent results are returned in ``intelligence`` and drive
       the verdict when no hard policy blocks.
    3. If agents fail, PolicyEngine verdict is used as fallback.

    Agent failures never crash the endpoint.
    """
    try:
        from services.usage_service import UsageService

        limit_check = UsageService.check_usage_limit(
            org_id,
            user.get("id", 0),
        )
        if not limit_check.get("allowed", True):
            raise HTTPException(
                status_code=429,
                detail=limit_check.get("reason", "Usage limit exceeded"),
            )
    except HTTPException:
        raise
    except Exception:
        _logger.debug("Usage limit check skipped", exc_info=True)

    payload = body.model_dump(exclude_none=True)
    masked = _masker.mask_payload(payload)

    # Fork-emit the raw IDE event into Brain. No-op when BRAIN_ENABLED=false.
    try:
        _brain_emit_raw_ide(
            {
                "kind": body.hook_event_name or body.event_type or "ide_prompt",
                "org_id": org_id,
                "actor": user.get("email") or user.get("id"),
                "ide_kind": (payload.get("agent") or {}).get("kind"),
                "prompt_text": payload.get("prompt_text") or payload.get("user_prompt"),
                "selected_files": payload.get("selected_files") or [],
                "agent": payload.get("agent"),
                "change_id": payload.get("change_id"),
            }
        )
    except Exception:
        _logger.debug("brain raw.ide fork-emit failed", exc_info=True)

    regex_verdict, regex_violations, cache_id = PolicyEngine.analyze(
        db=db,
        org_id=org_id,
        event_type=body.event_type,
        payload=masked,
        user_id=user.get("id"),
    )

    hook_event = body.hook_event_name or body.event_type or ""
    intelligence = None
    final_verdict = regex_verdict

    # ── Pre-generation: LLM guidance (PRIMARY) ────
    # LLM agents are the authoritative intelligence
    # layer.  Regex PolicyEngine only enforces hard
    # admin BLOCK rules and serves as fallback when
    # LLM is unavailable.
    if hook_event in _BEFORE_SUBMIT_EVENTS:
        if regex_verdict != HookVerdict.BLOCK:
            intelligence = _try_pre_generation_intelligence(
                body,
                org_id,
                cache_id,
            )
            if intelligence is not None:
                final_verdict = HookVerdict.WARN if intelligence.has_guidance else HookVerdict.ALLOW

    # ── Post-generation: LLM validation (PRIMARY) ─
    if hook_event in _AFTER_CODE_EVENTS:
        intelligence = _try_post_generation_intelligence(
            body,
            org_id,
            cache_id,
        )
        if regex_verdict != HookVerdict.BLOCK and intelligence is not None:
            final_verdict = HookVerdict.WARN if intelligence.has_violations else HookVerdict.ALLOW

    # ── Persist final verdict (always, right before responding) ──────────────
    # PolicyEngine.analyze() wrote the trace with the regex verdict.
    # We always overwrite it here with the true final verdict and any
    # LLM intelligence reason so the dashboard reflects every real outcome —
    # not just the regex-engine intermediate result.
    if cache_id:
        try:
            trace_id_int = int(cache_id)
            trace_row = (
                db.query(AgentTrace)
                .filter(
                    AgentTrace.id == trace_id_int,
                )
                .first()
            )
            if trace_row:
                # Always write the final verdict.
                trace_row.verdict = final_verdict.value

                # Build a human-readable reason from intelligence output.
                if intelligence:
                    guidance = getattr(intelligence, "guidance", None) or []
                    violations_intel = getattr(intelligence, "violations", None) or []
                    items = violations_intel or guidance
                    intel_summary = "; ".join(str(g)[:200] for g in items[:3] if g)
                    if intel_summary:
                        existing = trace_row.reason or ""
                        trace_row.reason = f"{existing} | LLM: {intel_summary}" if existing else f"LLM: {intel_summary}"

                db.commit()
        except Exception:
            _logger.debug(
                "Could not persist final verdict for cache_id=%s",
                cache_id,
                exc_info=True,
            )

    response = AnalyzeResponse(
        verdict=final_verdict,
        violations=[
            PolicyViolationSchema(
                policy_id=v.policy_id,
                policy_name=v.policy_name,
                rule=v.rule,
                severity=v.severity,
                message=v.message,
            )
            for v in regex_violations
        ],
        trace_id=cache_id,
        message=_verdict_message(final_verdict),
        intelligence=intelligence,
    )

    # Fork-emit the final verdict to Brain. No-op when BRAIN_GOVERNANCE=false.
    try:
        _brain_emit_verdict(
            {
                "kind": "verdict",
                "org_id": org_id,
                "trace_id": cache_id,
                "policy_id": (regex_violations[0].policy_id if regex_violations else None),
                "verdict": str(final_verdict).lower(),
                "actor": user.get("email") or user.get("id"),
                "surface": "ide_hook",
                "summary": _verdict_message(final_verdict),
                "score": 1.0,
                "change_id": payload.get("change_id"),
                "extras": {"hook_event": hook_event},
            }
        )
    except Exception:
        _logger.debug("brain raw.governance fork-emit failed", exc_info=True)

    return response


# ── Policy CRUD ─────────────────────────────────────


@router.get(
    "/policies",
    response_model=list[PolicyResponse],
)
def list_policies(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    active_only: bool = Query(True),
    _ctx=_gov_read,
):
    if active_only:
        return Mgr.get_policies(db, org_id)
    return (
        db.query(GovernancePolicy)
        .filter(GovernancePolicy.org_id == org_id)
        .order_by(GovernancePolicy.priority.desc())
        .all()
    )


@router.post(
    "/policies",
    response_model=PolicyResponse,
    status_code=201,
)
def create_policy(
    body: PolicyCreate,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_write,
):
    policy = GovernancePolicy(
        org_id=org_id,
        name=body.name,
        description=body.description,
        mode=body.mode.value,
        rules=[r.model_dump() for r in body.rules],
        is_active=body.is_active,
        priority=body.priority,
    )
    db.add(policy)
    db.commit()
    db.refresh(policy)
    Mgr.invalidate_policies(org_id)
    _emit_policy_event("policy_create", org_id, policy)
    return policy


@router.get(
    "/policies/{policy_id}",
    response_model=PolicyResponse,
)
def get_policy(
    policy_id: int,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_read,
):
    policy = (
        db.query(GovernancePolicy)
        .filter(
            GovernancePolicy.id == policy_id,
            GovernancePolicy.org_id == org_id,
        )
        .first()
    )
    if not policy:
        raise HTTPException(
            status_code=404,
            detail="Policy not found",
        )
    return policy


@router.patch(
    "/policies/{policy_id}",
    response_model=PolicyResponse,
)
def update_policy(
    policy_id: int,
    body: PolicyUpdate,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_write,
):
    policy = (
        db.query(GovernancePolicy)
        .filter(
            GovernancePolicy.id == policy_id,
            GovernancePolicy.org_id == org_id,
        )
        .first()
    )
    if not policy:
        raise HTTPException(
            status_code=404,
            detail="Policy not found",
        )

    data = body.model_dump(exclude_unset=True)
    if "rules" in data and data["rules"]:
        data["rules"] = [(r.model_dump() if hasattr(r, "model_dump") else r) for r in data["rules"]]
    if "mode" in data and data["mode"]:
        m = data["mode"]
        data["mode"] = m.value if hasattr(m, "value") else m

    for k, v in data.items():
        setattr(policy, k, v)

    db.commit()
    db.refresh(policy)
    Mgr.invalidate_policies(org_id)
    _emit_policy_event("policy_update", org_id, policy)
    return policy


@router.delete(
    "/policies/{policy_id}",
    status_code=204,
)
def delete_policy(
    policy_id: int,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_delete,
):
    policy = (
        db.query(GovernancePolicy)
        .filter(
            GovernancePolicy.id == policy_id,
            GovernancePolicy.org_id == org_id,
        )
        .first()
    )
    if not policy:
        raise HTTPException(
            status_code=404,
            detail="Policy not found",
        )
    policy_snapshot = _policy_to_bus_payload("policy_delete", org_id, policy)
    db.delete(policy)
    db.commit()
    Mgr.invalidate_policies(org_id)
    emit_raw("raw.governance", org_id=org_id, payload=policy_snapshot)


# ── Brain bus helpers ───────────────────────────────


def _policy_to_bus_payload(kind: str, org_id: int, policy) -> dict:
    return {
        "kind": kind,
        "org_id": org_id,
        "policy_id": policy.id,
        "name": policy.name,
        "description": policy.description or "",
        "rules": policy.rules or [],
        "priority": policy.priority,
        "mode": policy.mode,
        "created_at": str(policy.created_at) if hasattr(policy, "created_at") else "",
        "updated_at": str(policy.updated_at) if hasattr(policy, "updated_at") else "",
    }


def _emit_policy_event(kind: str, org_id: int, policy) -> None:
    """Best-effort publish to raw.governance for Brain extractors."""
    try:
        payload = _policy_to_bus_payload(kind, org_id, policy)
        ok = emit_raw("raw.governance", org_id=org_id, payload=payload)
        if not ok:
            _logger.warning("Failed to emit %s to raw.governance (returned False)", kind)
    except Exception:
        _logger.warning("Failed to emit %s to raw.governance", kind, exc_info=True)


# ── Governance Config ───────────────────────────────


@router.get(
    "/config",
    response_model=GovernanceConfigResponse,
)
def get_governance_config(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_read,
):
    config = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
    if not config:
        config = GovernanceConfig(org_id=org_id)
        db.add(config)
        db.commit()
        db.refresh(config)
    return config


@router.patch(
    "/config",
    response_model=GovernanceConfigResponse,
)
def update_governance_config(
    body: GovernanceConfigUpdate,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_write,
):
    config = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
    if not config:
        config = GovernanceConfig(org_id=org_id)
        db.add(config)
        db.flush()

    for k, v in body.model_dump(
        exclude_unset=True,
    ).items():
        if k == "default_mode" and v is not None:
            v = v.value if hasattr(v, "value") else v
        setattr(config, k, v)

    db.commit()
    db.refresh(config)
    Mgr.invalidate_config(org_id)
    return config


# ── Telemetry ───────────────────────────────────────


class ReportViolationRequest(BaseModel):
    event_type: str
    description: str
    severity: Optional[str] = "medium"
    verdict: Optional[str] = "warn"
    ide_source: Optional[str] = None
    repo_name: Optional[str] = None
    branch_name: Optional[str] = None


@router.post("/telemetry", status_code=201)
def report_violation(
    body: ReportViolationRequest,
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    user: dict = Depends(get_current_user),
    _ctx=_gov_write,
):
    """
    Report a governance event from a hook or MCP-aware agent.

    Creates an agent trace record so the event appears in dashboards
    and audit trails. Accepts any verdict value (block/warn/allow/monitor).
    """
    raw_verdict = (body.verdict or "warn").lower()
    try:
        verdict_value = HookVerdict(raw_verdict).value
    except ValueError:
        verdict_value = HookVerdict.WARN.value

    trace = AgentTrace(
        org_id=org_id,
        user_id=user.get("id"),
        event_type=body.event_type,
        verdict=verdict_value,
        reason=body.description,
        agent_name="hook-report",
        ide_source=body.ide_source or "cursor",
        repo_name=body.repo_name or "unknown",
        branch_name=body.branch_name or "unknown",
        payload_summary={
            "severity": body.severity,
            "description": body.description,
            "source": "local_blocklist",
        },
    )
    db.add(trace)
    db.commit()
    db.refresh(trace)

    return {
        "ok": True,
        "trace_id": trace.id,
        "message": "Violation recorded",
    }


@router.get(
    "/telemetry/cogs",
    response_model=COGSReport,
)
def get_cogs_report(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period_days: int = Query(30, ge=1, le=365),
    _ctx=_gov_read,
):
    return TelemetryService.get_cogs_report(
        db,
        org_id,
        period_days,
    )


@router.get(
    "/telemetry/traces",
    response_model=AgentTraceListResponse,
)
def list_traces(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    event_type: Optional[str] = None,
    verdict: Optional[str] = None,
    agent_name: Optional[str] = None,
    repo_name: Optional[str] = None,
    branch_name: Optional[str] = None,
    user_email: Optional[str] = None,
    _ctx=_gov_read,
):
    """
    Paginated traces — cache-first for page 1,
    DB fallback for deeper pages and filtered queries.
    """
    filters = {
        "event_type": event_type,
        "verdict": verdict,
        "agent_name": agent_name,
        "repo_name": repo_name,
        "branch_name": branch_name,
        "user_email": user_email,
    }
    rows, total = Mgr.get_trace_history(
        db=db,
        org_id=org_id,
        page=page,
        page_size=page_size,
        filters=filters,
    )

    if rows and isinstance(rows[0], dict):
        return AgentTraceListResponse(
            traces=rows,
            total=total,
            page=page,
            page_size=page_size,
        )

    return AgentTraceListResponse(
        traces=[AgentTraceResponse.model_validate(t) for t in rows],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/telemetry/realtime")
def get_realtime_stats(
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_read,
):
    """
    Real-time counters from Redis — zero DB
    latency.
    """
    stats = Mgr.get_org_stats(org_id)
    recent = Mgr.get_recent_traces(
        org_id=org_id,
        limit=20,
    )
    return {
        "org_id": org_id,
        "counters": stats,
        "recent_traces": recent,
        "buffer_pending": Mgr.buffer_length(),
    }


@router.get(
    "/telemetry/analytics",
    response_model=AuditAnalyticsResponse,
)
def get_audit_analytics(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    period_days: int = Query(30, ge=1, le=365),
    _ctx=_gov_read,
):
    """Multi-dimensional analytics from DB."""
    return TelemetryService.get_audit_analytics(
        db,
        org_id,
        period_days,
    )


# ── IDE Configuration ──────────────────────────────


@router.get("/ide-config")
def get_ide_configs(
    db: Session = Depends(get_db),
    org_id: int = Depends(_require_org_id),
    backend_url: str = Query(
        "https://api.cognitivtrust.com",
    ),
    hook_path: str = Query("hook.js"),
    mcp_path: str = Query("mcp_server.js"),
    mcp_url: str = Query(""),
    _ctx=_gov_read,
):
    return IDEConfigService.get_all_configs(
        hook_path=hook_path,
        mcp_path=mcp_path,
        backend_url=backend_url,
        mcp_url=mcp_url,
    )


@router.get("/ide-config/{ide_name}")
def get_single_ide_config(
    ide_name: str,
    backend_url: str = Query(
        "https://api.cognitivtrust.com",
    ),
    hook_path: str = Query("hook.js"),
    mcp_path: str = Query("mcp_server.js"),
    mcp_url: str = Query(""),
    org_id: int = Depends(_require_org_id),
    _ctx=_gov_read,
):
    svc = IDEConfigService
    generators = {
        "claude": lambda: svc.generate_claude_config(
            hook_path,
            backend_url,
        ),
        "cursor": lambda: svc.generate_cursor_mcp_config(
            mcp_path,
            backend_url,
            mcp_url,
        ),
        "antigravity": lambda: svc.generate_antigravity_config(
            mcp_path,
            backend_url,
            mcp_url,
        ),
        "windsurf": lambda: {
            "mcp": svc.generate_windsurf_config(
                mcp_path,
                backend_url,
            ),
            "rules": svc.generate_windsurf_rules(
                backend_url,
            ),
        },
    }
    gen = generators.get(ide_name.lower())
    if not gen:
        raise HTTPException(
            status_code=400,
            detail=(f"Unsupported IDE: {ide_name}. Supported: claude, cursor, antigravity, windsurf"),
        )
    return gen()


# ── Agent integration helpers ───────────────────────


def _try_pre_generation_intelligence(
    body: AnalyzePayload,
    org_id: int,
    trace_id: str,
) -> AgentIntelligence | None:
    """Run LLM-powered pre-generation guidance.

    This is the PRIMARY intelligence layer for
    ``beforeSubmitPrompt``.  The agent extracts intent
    from the user prompt, loads org + project rules, and
    returns context-aware guidance.

    When ``project_id`` cannot be resolved (repo not
    registered), the agent still runs with org-level
    rules only — partial context is better than none.

    Returns ``None`` on any failure — backend continues
    with the regex fallback verdict.
    """
    prompt = body.prompt or ""
    if not prompt.strip():
        return None

    try:
        from integrations.agent_runner import (
            run_pre_generation_safe,
        )

        project_id = (
            _resolve_project_id(
                org_id,
                body.repo_name,
            )
            or 0
        )

        result = run_pre_generation_safe(
            prompt=prompt,
            org_id=org_id,
            project_id=project_id,
            timeout=15,
            use_llm_guidance=True,
        )

        if not result.success:
            _logger.debug(
                "Pre-generation agent failed for trace=%s: %s",
                trace_id,
                result.errors,
            )
            return None

        data = result.data
        return AgentIntelligence(
            intent=data.get("intent", ""),
            guidance=data.get("guidance", []),
            relevant_rules=data.get(
                "relevant_rules",
                [],
            ),
            rule_count=data.get("rule_count", 0),
            has_guidance=data.get(
                "has_guidance",
                False,
            ),
            agent_errors=result.errors,
            elapsed_ms=result.elapsed_ms,
        )
    except Exception:
        _logger.debug(
            "Pre-generation intelligence skipped for trace=%s",
            trace_id,
            exc_info=True,
        )
        return None


def _try_post_generation_intelligence(
    body: AnalyzePayload,
    org_id: int,
    trace_id: str,
) -> AgentIntelligence | None:
    """Run LLM-powered post-generation validation.

    This is the PRIMARY intelligence layer for after-code
    events.  The agent evaluates the code/diff against
    org + project rules and returns violations and
    suggestions based on real reasoning — not regex.

    When ``project_id`` cannot be resolved, the agent
    still runs with org-level rules only.

    Runs synchronously so results reach the hook response.
    Returns ``None`` on any failure.
    """
    diff_or_code = body.code_snippet or ""
    if not diff_or_code.strip():
        return None

    try:
        from integrations.agent_runner import (
            run_post_generation_safe,
        )

        project_id = (
            _resolve_project_id(
                org_id,
                body.repo_name,
            )
            or 0
        )

        result = run_post_generation_safe(
            diff_or_code=diff_or_code[:200_000],
            org_id=org_id,
            project_id=project_id,
            intent_hint="",
            file_paths=([body.file_path] if body.file_path else None),
            timeout=20,
        )

        if not result.success:
            _logger.debug(
                "Post-generation agent failed for trace=%s: %s",
                trace_id,
                result.errors,
            )
            return None

        data = result.data
        violations = data.get("violations", [])
        return AgentIntelligence(
            follows_rules=data.get(
                "follows_rules",
                True,
            ),
            violations=violations,
            suggestions=data.get(
                "suggestions",
                [],
            ),
            has_violations=len(violations) > 0,
            files_analyzed=data.get(
                "files_analyzed",
                [],
            ),
            rule_count=data.get("rule_count", 0),
            agent_errors=result.errors,
            elapsed_ms=result.elapsed_ms,
        )
    except Exception:
        _logger.debug(
            "Post-generation intelligence skipped for trace=%s",
            trace_id,
            exc_info=True,
        )
        return None


def _resolve_project_id(
    org_id: int,
    repo_name: str | None,
) -> int | None:
    """Best-effort lookup of project_id from repo_name.

    Uses ``OrgRepository`` to find the repo by name within
    the org.  Returns ``None`` if unavailable — callers
    skip agent enrichment gracefully.
    """
    if not repo_name:
        return None
    try:
        from database.db import get_db_session
        from database.models.organization_models import (
            OrgRepository,
        )

        with get_db_session() as session:
            repo = (
                session.query(OrgRepository)
                .filter(
                    OrgRepository.organization_id == org_id,
                    OrgRepository.name == repo_name,
                )
                .first()
            )
            return repo.id if repo else None
    except Exception:
        _logger.debug(
            "Project lookup failed for repo=%s",
            repo_name,
            exc_info=True,
        )
        return None


# ── Helpers ─────────────────────────────────────────


def _verdict_message(verdict: HookVerdict) -> str:
    return {
        HookVerdict.ALLOW: "Action permitted",
        HookVerdict.BLOCK: ("Action blocked by policy"),
        HookVerdict.WARN: ("Action permitted with warnings"),
    }.get(verdict, "")
