"""Evaluate agent payloads against org governance policies.

Phase 1 additions:
- Populates new AgentTrace columns (model_id, tokens, cost, prompt_hash,
  feature_tag, workspace_path, conversation_id, hook_latency_ms)
- Detects and links retry traces via prompt_hash + conversation_id
- Creates/updates DevSession rows for session lifecycle tracking
- Computes estimated_cost_usd using MODEL_PRICING config

Phase 1 Enhancement additions:
- Calls prompt_classifier for intent + complexity on every trace (deterministic hot path)
- Dispatches async LLM enrichment via Celery for AI-powered classification
- Populates generation_id, composer_mode, context window, tool metrics
- Builds trace_relationships edges (Context Graph seed)
- Increments session counters (tool_calls, file_edits, subagents, compactions)
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from api.v1.schemas.governance import HookVerdict
from database.models.governance_models import AgentTrace, GovernanceConfig
from services.governance.data_manager import GovernanceDataManager as Mgr
from services.metrics.feature_tagger import extract as extract_feature_tag
from services.metrics.model_pricing import compute_cost_usd
from services.metrics.outcome_inference import infer_outcome
from services.metrics.prompt_classifier import classify_intent, score_complexity
from services.metrics.relationship_builder import (
    link_trace_to_commit,
    link_trace_to_file_edit,
    link_trace_to_session,
    link_trace_to_tool_use,
)
from services.metrics.session_manager import finalize_session, upsert_session

_logger = logging.getLogger(__name__)

# ── Agent Decision Trail: event-type sets (module-level, created once) ───────
# Defined here so PolicyEngine.analyze() and tests can import them directly.
_PROMPT_EVENTS: frozenset[str] = frozenset(
    [
        "beforeSubmitPrompt",
        "UserPromptSubmit",
    ]
)
_EDIT_EVENTS: frozenset[str] = frozenset(
    [
        "afterFileEdit",
        "PostToolUse",
        "PostToolUseFailure",
    ]
)
_THOUGHT_EVENTS: frozenset[str] = frozenset(
    [
        "afterAgentThought",
    ]
)

# Time window for retry detection: traces with same prompt_hash + conversation_id
# within this window are considered retries of the same prompt.
_RETRY_WINDOW_MINUTES = 5

# Stop events that trigger session finalization
_SESSION_STOP_EVENTS = frozenset(["stop", "sessionEnd", "SessionEnd", "SessionStop", "SubagentStop"])

# Events that increment specific session counters
_TOOL_USE_EVENTS = frozenset(["postToolUse", "PostToolUse", "afterShellExecution", "afterMCPExecution"])
_FILE_EDIT_EVENTS = frozenset(["afterFileEdit"])
_SUBAGENT_EVENTS = frozenset(["subagentStart", "SubagentStart"])
_COMPACT_EVENTS = frozenset(["preCompact", "PreCompact"])

# ── Brain bridge (additive; no-op if BRAIN_GOVERNANCE=false) ──
try:
    from services.brain_bridge import (
        fork_emit_governance_verdict as _brain_emit_verdict,
    )
except Exception:  # pragma: no cover

    def _brain_emit_verdict(*_a, **_kw):  # type: ignore[no-redef]
        return None


@dataclass
class PolicyViolation:
    policy_id: int
    policy_name: str
    rule: str
    severity: str
    message: str


# MCP/tool events where we also want to capture the tool_input
_MCP_TOOL_EVENTS: frozenset[str] = frozenset(
    [
        "PostToolUse",
        "PostToolUseFailure",
        "PreToolUse",
        "afterShellExecution",
    ]
)


def _build_payload_summary(payload: dict, event_type: str) -> dict:
    """Build the payload_summary dict stored on AgentTrace.

    Always captures command + file_path (original behaviour).
    For MCP/tool events also captures a truncated tool_input so you can
    see *what* was passed to the tool without storing the full payload.
    """
    summary: dict = {k: payload.get(k) for k in ("command", "file_path") if k in payload}
    if event_type in _MCP_TOOL_EVENTS:
        tool_input = payload.get("tool_input") or ""
        if tool_input:
            summary["tool_input"] = tool_input[:2000]
    return summary


class PolicyEngine:
    @staticmethod
    def analyze(
        *,
        db: Session,
        org_id: int,
        event_type: str,
        payload: Dict[str, Any],
        user_id: Optional[int],
    ) -> Tuple[HookVerdict, List[PolicyViolation], str]:
        policies = Mgr.get_policies(db, org_id)
        violations: List[PolicyViolation] = []
        matched_enforce = False

        for pol in policies:
            rules = pol.rules or []
            if isinstance(rules, dict):
                rules = [rules]
            for rule in rules:
                if not isinstance(rule, dict):
                    continue
                pattern = rule.get("pattern") or ""
                target = rule.get("target") or "command"
                severity = rule.get("severity") or "medium"
                message = rule.get("message") or "Policy rule matched"
                field_val = payload.get(target) or ""
                if not pattern or field_val is None:
                    continue
                try:
                    if not re.search(pattern, str(field_val), re.IGNORECASE):
                        continue
                except re.error:
                    continue
                violations.append(
                    PolicyViolation(
                        policy_id=pol.id,
                        policy_name=pol.name,
                        rule=pattern,
                        severity=severity,
                        message=message,
                    )
                )
                if pol.mode == "enforce":
                    matched_enforce = True

        if matched_enforce:
            verdict = HookVerdict.BLOCK
            enforce_violations = [
                v for v in violations if any(p.id == v.policy_id and p.mode == "enforce" for p in policies)
            ]
            if enforce_violations:
                violations = enforce_violations
        elif violations:
            verdict = HookVerdict.WARN
        else:
            verdict = HookVerdict.ALLOW

        # ── Metrics enrichment (Phase 1) ──────────────────────────────
        # Note: payload may be privacy-masked — cast numeric fields safely
        model_id = payload.get("model_id") or None
        _raw_in = payload.get("input_tokens")
        _raw_out = payload.get("output_tokens")
        try:
            input_tokens = int(_raw_in) if _raw_in not in (None, "", "[REDACTED]") else None
        except (ValueError, TypeError):
            input_tokens = None
        try:
            output_tokens = int(_raw_out) if _raw_out not in (None, "", "[REDACTED]") else None
        except (ValueError, TypeError):
            output_tokens = None
        prompt_hash = payload.get("prompt_hash") or None
        hook_latency_ms = payload.get("hook_latency_ms")
        workspace_path = payload.get("workspace_path") or None
        conversation_id = payload.get("conversation_id") or None
        branch_name = payload.get("branch_name") or None

        # Cost calculation
        estimated_cost = compute_cost_usd(model_id, input_tokens, output_tokens)

        # Feature tag extraction
        org_patterns = PolicyEngine._get_org_patterns(db, org_id)
        feature_tag = extract_feature_tag(branch_name, org_patterns)

        # Retry detection
        retry_of_trace_id = None
        if prompt_hash and conversation_id:
            retry_of_trace_id = PolicyEngine._find_retry_parent(db, org_id, prompt_hash, conversation_id)

        # ── Phase 1 Enhancement: Prompt intelligence ─────────────────
        prompt_text = payload.get("prompt") or ""
        tool_name = payload.get("tool_name") or None
        file_path = payload.get("file_path") or None
        attachments = payload.get("attachments") or []
        attachments_count = len(attachments) if attachments else 0

        # subagent identity (Phase 1E gap fix)
        subagent_type = payload.get("subagent_type") or None

        # modified_files: sent as list by hook on afterFileEdit / subagentStop
        modified_files = payload.get("modified_files") or []
        modified_files_count = len(modified_files) if modified_files else None

        prompt_intent, intent_confidence = classify_intent(
            prompt=prompt_text,
            tool_name=tool_name,
            file_path=file_path,
            attachments=attachments,
        )

        composer_mode = payload.get("composer_mode") or None
        context_tokens_val = payload.get("context_tokens")
        prompt_complexity = score_complexity(
            attachments_count=attachments_count,
            context_tokens=context_tokens_val,
            file_count=attachments_count,
            prompt_length=len(prompt_text),
            composer_mode=composer_mode,
        )

        # ── Agent Decision Trail: content capture (Layer 1) ──────────
        # (event-type sets are module-level constants — not redefined here)

        # prompt_text: store raw prompt only for prompt-submission events
        stored_prompt_text = prompt_text[:4000] if event_type in _PROMPT_EVENTS and prompt_text else None

        # code_snippet: store edited code content for file-edit / tool events
        raw_code_snippet = payload.get("code_snippet") or ""
        stored_code_snippet = raw_code_snippet[:8000] if event_type in _EDIT_EVENTS and raw_code_snippet else None

        # exit_code: shell/tool exit status
        stored_exit_code = payload.get("exit_code")

        # thought_summary: agent reasoning captured on afterAgentThought
        # The thought text arrives via the "code_snippet" or "prompt" field
        stored_thought_summary: str | None = None
        if event_type in _THOUGHT_EVENTS:
            thought_src = raw_code_snippet or prompt_text or ""
            stored_thought_summary = thought_src[:500] if thought_src else None

        # ── Layer 2: Deterministic outcome inference ──────────────────
        inferred_outcome = infer_outcome(
            event_type=event_type,
            verdict=verdict.value,
            stop_status=payload.get("stop_status"),
            exit_code=stored_exit_code,
            tool_output_summary=payload.get("tool_output_summary"),
        )
        reported_outcome = payload.get("generation_outcome")
        generation_outcome = reported_outcome if reported_outcome else inferred_outcome

        trace = AgentTrace(
            org_id=org_id,
            user_id=user_id,
            policy_id=violations[0].policy_id if violations else None,
            event_type=event_type,
            agent_name=payload.get("agent_name"),
            ide_source=payload.get("ide_source"),
            repo_name=payload.get("repo_name"),
            branch_name=branch_name,
            commit_sha=payload.get("commit_sha"),
            working_directory=payload.get("working_directory"),
            user_email=payload.get("user_email"),
            payload_summary=_build_payload_summary(payload, event_type),
            verdict=verdict.value,
            reason="; ".join(v.message for v in violations[:3]) or None,
            # Phase 1 columns
            conversation_id=conversation_id,
            workspace_path=workspace_path,
            model_id=model_id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost,
            prompt_hash=prompt_hash,
            retry_of_trace_id=retry_of_trace_id,
            hook_latency_ms=hook_latency_ms,
            feature_tag=feature_tag,
            # Phase 1 Enhancement columns
            generation_id=payload.get("generation_id") or None,
            composer_mode=composer_mode,
            is_background_agent=payload.get("is_background_agent"),
            transcript_path=payload.get("transcript_path") or None,
            cursor_version=payload.get("cursor_version") or None,
            prompt_intent=prompt_intent if prompt_intent != "unknown" else None,
            prompt_complexity=prompt_complexity,
            intent_confidence=intent_confidence if intent_confidence > 0 else None,
            tool_duration_ms=payload.get("tool_duration_ms"),
            tool_output_summary=payload.get("tool_output_summary") or None,
            stop_status=payload.get("stop_status") or None,
            loop_count=payload.get("loop_count"),
            context_usage_pct=payload.get("context_usage_percent"),
            context_tokens=context_tokens_val,
            context_window_size=payload.get("context_window_size"),
            attachments_count=attachments_count if attachments_count > 0 else None,
            subagent_type=subagent_type,
            modified_files_count=modified_files_count,
            # Agent Decision Trail — Layer 1 content capture
            prompt_text=stored_prompt_text,
            code_snippet=stored_code_snippet,
            exit_code=stored_exit_code,
            thought_summary=stored_thought_summary,
            # Layer 2 — deterministic outcome inference
            generation_outcome=generation_outcome,
        )
        db.add(trace)
        db.flush()

        # ── Context Graph seed: build relationships ──────────────────
        if conversation_id:
            link_trace_to_session(
                db=db,
                org_id=org_id,
                trace_id=trace.id,
                conversation_id=conversation_id,
                event_type=event_type,
            )

        if event_type in _FILE_EDIT_EVENTS and file_path:
            link_trace_to_file_edit(
                db=db,
                org_id=org_id,
                trace_id=trace.id,
                file_path=file_path,
            )

        # For subagentStop, link each file in modified_files as a file-edit relationship
        _SUBAGENT_STOP_EVENTS = frozenset(["subagentStop", "SubagentStop"])
        if event_type in _SUBAGENT_STOP_EVENTS and modified_files:
            for mf in modified_files[:20]:  # cap at 20 to avoid runaway inserts
                if isinstance(mf, str) and mf:
                    link_trace_to_file_edit(
                        db=db,
                        org_id=org_id,
                        trace_id=trace.id,
                        file_path=mf,
                    )

        if event_type in _TOOL_USE_EVENTS and tool_name:
            link_trace_to_tool_use(
                db=db,
                org_id=org_id,
                trace_id=trace.id,
                tool_name=tool_name,
                duration_ms=payload.get("tool_duration_ms"),
            )

        # Layer 3 — Trace → commit edge (when commit_sha is available)
        commit_sha = payload.get("commit_sha")
        if commit_sha:
            link_trace_to_commit(
                db=db,
                org_id=org_id,
                trace_id=trace.id,
                commit_sha=commit_sha,
                branch_name=branch_name,
            )

        # ── Session lifecycle ──────────────────────────────────────
        if conversation_id:
            if event_type in _SESSION_STOP_EVENTS:
                finalize_session(
                    db=db,
                    conversation_id=conversation_id,
                    status="completed",
                    end_reason=payload.get("session_reason") or payload.get("stop_status") or "completed",
                    session_duration_ms=payload.get("session_duration_ms"),
                )
            else:
                upsert_session(
                    db=db,
                    org_id=org_id,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    workspace_path=workspace_path,
                    ide_source=payload.get("ide_source"),
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=estimated_cost,
                    composer_mode=composer_mode,
                    is_background_agent=payload.get("is_background_agent"),
                    event_type=event_type,
                    prompt_intent=prompt_intent if prompt_intent != "unknown" else None,
                    modified_files_count=modified_files_count or 0,
                )

        db.commit()
        db.refresh(trace)

        try:
            _brain_emit_verdict(
                {
                    "kind": "verdict",
                    "org_id": org_id,
                    "trace_id": str(trace.id),
                    "policy_id": violations[0].policy_id if violations else None,
                    "verdict": verdict.value.lower() if hasattr(verdict, "value") else str(verdict).lower(),
                    "severity": violations[0].severity if violations else "low",
                    "actor": payload.get("user_email") or payload.get("user_id"),
                    "surface": "policy_engine",
                    "summary": violations[0].message if violations else "no_policy_violation",
                    "rationale": "; ".join(v.message for v in violations[:3]) or None,
                    "repo": payload.get("repo_name"),
                    "paths": [payload.get("file_path")] if payload.get("file_path") else [],
                    "score": 1.0 if verdict == HookVerdict.ALLOW else 0.0,
                    "extras": {"event_type": event_type, "agent": payload.get("agent_name")},
                }
            )
        except Exception:
            pass
        # ── Push trace snapshot to Redis metrics buffer (non-blocking) ─
        try:
            from services.cache.trace_buffer import push_trace

            push_trace(
                {
                    "id": trace.id,
                    "org_id": org_id,
                    "user_id": user_id,
                    "event_type": event_type,
                    "verdict": verdict.value,
                    "model_id": model_id,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "estimated_cost_usd": float(estimated_cost) if estimated_cost else None,
                    "feature_tag": feature_tag,
                    "conversation_id": conversation_id,
                    "branch_name": branch_name,
                    "repo_name": payload.get("repo_name"),
                    "generation_outcome": generation_outcome,
                    "prompt_intent": prompt_intent if prompt_intent != "unknown" else None,
                    "prompt_complexity": prompt_complexity,
                    "created_at": trace.created_at.isoformat() if trace.created_at else None,
                }
            )
            from services.cache.metrics_cache import invalidate_org

            invalidate_org(org_id)
        except Exception:
            pass  # cache failure must never affect the governance response

        PolicyEngine._dispatch_ai_enrichment(
            trace_id=trace.id,
            prompt_text=prompt_text,
            tool_name=tool_name,
            file_path=file_path,
            attachments_count=attachments_count,
            composer_mode=composer_mode,
            event_type=event_type,
            context_tokens=context_tokens_val,
            branch_name=branch_name,
            org_id=org_id,
            conversation_id=conversation_id,
            is_session_stop=event_type in _SESSION_STOP_EVENTS,
        )

        try:
            _brain_emit_verdict(
                {
                    "kind": "verdict",
                    "org_id": org_id,
                    "trace_id": str(trace.id),
                    "policy_id": violations[0].policy_id if violations else None,
                    "verdict": verdict.value.lower() if hasattr(verdict, "value") else str(verdict).lower(),
                    "severity": violations[0].severity if violations else "low",
                    "actor": payload.get("user_email") or payload.get("user_id"),
                    "surface": "policy_engine",
                    "summary": violations[0].message if violations else "no_policy_violation",
                    "rationale": "; ".join(v.message for v in violations[:3]) or None,
                    "repo": payload.get("repo_name"),
                    "paths": [payload.get("file_path")] if payload.get("file_path") else [],
                    "score": 1.0 if verdict == HookVerdict.ALLOW else 0.0,
                    "extras": {"event_type": event_type, "agent": payload.get("agent_name")},
                }
            )
        except Exception:
            pass

        return verdict, violations, str(trace.id)

    @staticmethod
    def _get_org_patterns(db: Session, org_id: int) -> Optional[list]:
        """Fetch org-level feature_tag_patterns from GovernanceConfig."""
        try:
            config = db.query(GovernanceConfig).filter(GovernanceConfig.org_id == org_id).first()
            if config and config.feature_tag_patterns:
                return config.feature_tag_patterns
        except Exception:
            pass
        return None

    @staticmethod
    def _find_retry_parent(
        db: Session,
        org_id: int,
        prompt_hash: str,
        conversation_id: str,
    ) -> Optional[int]:
        """Find the most recent prior trace with same prompt_hash + conversation_id."""
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(minutes=_RETRY_WINDOW_MINUTES)
            parent = (
                db.query(AgentTrace)
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.prompt_hash == prompt_hash,
                    AgentTrace.conversation_id == conversation_id,
                    AgentTrace.created_at >= cutoff,
                )
                .order_by(AgentTrace.created_at.desc())
                .first()
            )
            return parent.id if parent else None
        except Exception:
            return None

    @staticmethod
    def _dispatch_ai_enrichment(
        *,
        trace_id: int,
        prompt_text: str,
        tool_name: Optional[str],
        file_path: Optional[str],
        attachments_count: int,
        composer_mode: Optional[str],
        event_type: str,
        context_tokens: Optional[int],
        branch_name: Optional[str],
        org_id: int,
        conversation_id: Optional[str],
        is_session_stop: bool,
    ) -> None:
        """Fire-and-forget async LLM enrichment tasks.

        Per-trace: dispatches prompt intent AI classification for traces
        that have meaningful prompt text (>20 chars).

        Per-session: on session stop events, dispatches session-level work
        classification + feature tag enrichment.
        """
        try:
            from tasks.metrics_intelligence_tasks import (
                run_prompt_intent_enrichment,
            )

            if prompt_text and len(prompt_text.strip()) > 20:
                run_prompt_intent_enrichment.delay(
                    trace_id=trace_id,
                    prompt=prompt_text[:4000],
                    tool_name=tool_name,
                    file_path=file_path,
                    attachments_count=attachments_count,
                    composer_mode=composer_mode,
                    event_type=event_type,
                    context_tokens=context_tokens,
                    branch_name=branch_name,
                    org_id=str(org_id),
                )

            if is_session_stop and conversation_id:
                PolicyEngine._dispatch_session_enrichment(
                    conversation_id=conversation_id,
                    branch_name=branch_name,
                    org_id=org_id,
                )

        except Exception:
            _logger.debug(
                "policy_engine.ai_dispatch_skipped trace_id=%s (Celery unavailable or import error)",
                trace_id,
                exc_info=True,
            )

    @staticmethod
    def _dispatch_session_enrichment(
        *,
        conversation_id: str,
        branch_name: Optional[str],
        org_id: int,
    ) -> None:
        """Dispatch session-level LLM enrichment on session finalization."""
        try:
            from database.models.metrics_models import DevSession
            from database.session import get_db
            from tasks.metrics_intelligence_tasks import run_session_enrichment

            db = next(get_db())
            try:
                session = db.query(DevSession).filter(DevSession.conversation_id == conversation_id).first()
                if session:
                    run_session_enrichment.delay(
                        session_id=session.id,
                        conversation_id=conversation_id,
                        branch_name=branch_name,
                        org_id=str(org_id),
                    )
            finally:
                db.close()
        except Exception:
            _logger.debug(
                "policy_engine.session_enrichment_dispatch_skipped conversation_id=%s",
                conversation_id,
                exc_info=True,
            )
