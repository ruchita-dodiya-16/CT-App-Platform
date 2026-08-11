from __future__ import annotations

import json
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, TypedDict

from policy_intelligence.agent_json import run_json_agent
from policy_intelligence.sdk_runner import get_token_usage, reset_token_usage
from pydantic import ValidationError

from services.governance.masking import PrivacyMasker
from services.mcp_security.brain_context import (
    fetch_for_intent as fetch_brain_context,
    public_summary as brain_public_summary,
    render_brief_section as render_brain_section,
    render_compliance_section as render_brain_compliance_section,
)
from services.mcp_security.brief_renderer import render
from services.mcp_security.context_store import put as put_context
from services.mcp_security.decision_store import list as list_decisions
from services.mcp_security.errors import MCP_SECURITY_CONTEXT_TTL_HOURS, LLMContractValidationError, MCPSecurityError
from services.mcp_security.knowledge import loader as knowledge
from services.mcp_security.llm_contracts import IntentClassifierOutput
from services.mcp_security.rules_merger import _DEFAULTS, merge

_logger = logging.getLogger(__name__)
_OBJECT_ID_RE = re.compile(r"\{[a-zA-Z_]+_?id\}|/:[a-zA-Z_]+_?id\b")

_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b"), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b"), "[REDACTED_JWT]"),
    (
        re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----[\s\S]+?-----END [A-Z ]+PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"), "[REDACTED_IP]"),
)


def _redact_free_text(value: str) -> str:
    redacted = value
    for pattern, replacement in _REDACTION_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


_TASK_TO_CONCERN = {
    "crud": "crud",
    "auth": "auth",
    "file_io": "file_io",
    "external_http": "external_call",
    "llm_agent": "llm_agent",
    "microservices": "microservices",
}


class IntentResult(TypedDict, total=False):
    context_id: str
    brief_text: str
    expires_at: str
    brain_context: dict


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(value: datetime) -> str:
    return value.replace(microsecond=0).isoformat()


def _validate_inputs(task: str, files_touched: list[str]) -> None:
    """Validate intent inputs.

    Plan §4.5 fix: accept full repo-relative paths instead of basenames.
    Sending basenames alone broke ``PolicyAtom.scope_path_glob`` and
    ``AdrAtom.linked_files_glob`` matching on the Brain side, so the
    org-specific atoms the IDE policy layer relies on were silently
    invisible. We keep the safety properties (no parent traversal, no
    absolute roots, no backslashes) but allow ``/`` segments.
    """

    if not task.strip():
        raise MCPSecurityError("task is required", status_code=400)
    if len(task.encode("utf-8")) > 8 * 1024:
        raise MCPSecurityError("task exceeds 8KB", status_code=400)
    if len(files_touched) > 64:
        raise MCPSecurityError("too many files_touched", status_code=400)
    for item in files_touched:
        stripped = (item or "").strip()
        if not stripped or len(stripped) > 512:
            raise MCPSecurityError("invalid_file_path", status_code=400)
        if "\\" in stripped or stripped.startswith("/"):
            raise MCPSecurityError("invalid_file_path", status_code=400)
        if ".." in stripped.split("/"):
            raise MCPSecurityError("invalid_file_path", status_code=400)


def _fallback_classifier(task: str) -> IntentClassifierOutput:
    lowered = task.lower()
    task_types: list[str] = []
    letters: list[str] = []
    for concern in ("crud", "auth", "file_io", "external_call", "llm_agent", "microservices"):
        pack = knowledge.get_question_pack(concern)
        if any(keyword in lowered for keyword in pack.keywords):
            task_types.append("external_http" if concern == "external_call" else concern)
    if not task_types:
        task_types.append("read_only")
    for letter in ("S", "T", "R", "I", "D", "E", "PI", "MP", "CC", "HV"):
        pack = knowledge.get_question_pack(letter)
        if any(keyword in lowered for keyword in pack.keywords):
            letters.append(letter)
    object_id_in_path = bool(_OBJECT_ID_RE.search(task))
    if object_id_in_path:
        for extra in ("E", "I"):
            if extra not in letters:
                letters.append(extra)
    trust_boundaries = (
        ["user→backend"]
        if any(task_type in {"crud", "state_change", "auth", "external_http"} for task_type in task_types)
        else ["none"]
    )
    return IntentClassifierOutput(
        task_types=task_types,
        stride_ai_letters=letters,
        trust_boundaries_crossed=trust_boundaries,
        object_id_in_path=object_id_in_path,
    )


def _required_controls(task_types: list[str], letters: list[str], merged_rules: dict) -> list[str]:
    controls: list[str] = []
    for letter in letters:
        controls.extend(knowledge.get_question_pack(letter).required_controls)
    for task_type in task_types:
        concern = _TASK_TO_CONCERN.get(task_type)
        if concern:
            controls.extend(knowledge.get_question_pack(concern).required_controls)
    controls.extend(_DEFAULTS["required_controls"])
    controls.extend(merged_rules["required_controls"])
    return list(dict.fromkeys(controls))


def run_secure_intent(
    *,
    user_id: int,
    org_id: Optional[int],
    project_id: Optional[int],
    task: str,
    files_touched: list[str],
    repo_signals: dict,
) -> IntentResult:
    _logger.info("mcp_security.intent.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user_id)
    started = _utcnow()
    _validate_inputs(task, files_touched)
    reset_token_usage()

    zero_config = org_id is None
    masked_task = _redact_free_text(PrivacyMasker().mask_payload({"task": task})["task"])
    merged_rules = merge(org_id=org_id, project_id=project_id)
    try:
        raw = run_json_agent(
            agent_key="secure_intent_classifier",
            user_message=json.dumps(
                {
                    "task": masked_task,
                    "repo_signals": repo_signals,
                    # Plan §4.5 — we now send full repo-relative paths
                    # rather than basenames so PolicyAtom.scope_path_glob
                    # and AdrAtom.linked_files_glob actually match in
                    # downstream Brain queries. Field name kept for
                    # back-compat with existing classifier prompts that
                    # treat the list as a hint regardless of shape.
                    "files_touched_basenames": files_touched,
                    "files_touched_paths": files_touched,
                }
            ),
            org_id=str(org_id) if org_id else None,
        )
        try:
            classified = IntentClassifierOutput.model_validate(raw)
        except ValidationError as exc:
            raise LLMContractValidationError("secure_intent_classifier", exc.errors()) from exc
    except Exception as exc:
        _logger.warning(
            "mcp_security.intent.llm_fallback agent_key=%s error_class=%s",
            "secure_intent_classifier",
            exc.__class__.__name__,
        )
        classified = _fallback_classifier(task)

    required_controls = _required_controls(
        list(classified.task_types), list(classified.stride_ai_letters), merged_rules
    )
    e8_refs = [
        entry.check_id
        for entry in knowledge.get_e8_for(control_ids=required_controls, letters=classified.stride_ai_letters)
    ]
    brief_text = render(
        {
            "task_types": list(classified.task_types),
            "stride_ai_letters": list(classified.stride_ai_letters),
            "trust_boundaries_crossed": list(classified.trust_boundaries_crossed),
            "object_id_in_path": classified.object_id_in_path,
            "required_controls": required_controls,
            "project_rules_must": [
                *merged_rules["must_emit"],
                *[f"{key}: {value}" for key, value in merged_rules["must_use"].items()],
            ],
            "defaults": _DEFAULTS["required_controls"],
            "e8_refs": e8_refs,
            # Pass the org's prohibited list so it appears in the brief as a
            # mandatory constraint section. Any org whose uploaded policy
            # documents specify prohibited patterns will have them surfaced
            # here automatically — no per-org code change required.
            "prohibited": list(merged_rules.get("prohibited", [])),
        }
    )

    # Pull organisational memory from Brain (best-effort, hard timeout). The
    # summary is what the agent sees in the response; the raw bundle is
    # persisted alongside the context record so plan_check / diff_review can
    # reuse it via context_id without a second Brain round trip.
    repo_full_name = repo_signals.get("repo_full_name") or repo_signals.get("repo")
    brain_summary = fetch_brain_context(
        org_id=org_id,
        repo=repo_full_name,
        files=list(files_touched),
        query=task,
        user_id=user_id,
    )
    brain_section = render_brain_section(brain_summary)
    if brain_section:
        brief_text = f"{brief_text}\n\n{brain_section}"
    # Plan §5.1 — pipe bundle.compliance (PolicyException /
    # DataClassification) + bundle.ownership.live_activity into the
    # brief. The agent reads the brief verbatim, so these blocks are
    # what surfaces "an exception is active here" / "Bob is editing
    # this file right now" without needing a separate Brain tool call.
    compliance_section = render_brain_compliance_section(brain_summary)
    if compliance_section:
        brief_text = f"{brief_text}\n\n{compliance_section}"

    now = _utcnow()
    expires_at = now + timedelta(hours=MCP_SECURITY_CONTEXT_TTL_HOURS)
    context_id = str(uuid.uuid4())
    put_context(
        {
            "context_id": context_id,
            "org_id": org_id or 0,
            "project_id": project_id,
            "created_at": _iso_utc(now),
            "expires_at": _iso_utc(expires_at),
            "task_types": list(classified.task_types),
            "stride_ai_letters": list(classified.stride_ai_letters),
            "required_controls": required_controls,
            "project_rules": merged_rules,
            "defaults": _DEFAULTS,
            "repo_signals": dict(repo_signals),
            "architecture_summary": {},
            "prior_decisions": list_decisions(org_id=org_id or 0, project_id=project_id, zero_config=zero_config),
            "brain_context": brain_summary,
        },
        zero_config=zero_config,
    )

    result: IntentResult = {
        "context_id": context_id,
        "brief_text": brief_text,
        "expires_at": _iso_utc(expires_at),
        "brain_context": brain_public_summary(brain_summary),
    }
    usage = get_token_usage()
    if usage:
        result["_token_usage"] = usage
    latency_ms = int((_utcnow() - started).total_seconds() * 1000)
    _logger.info(
        "mcp_security.intent.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        f"context_id={context_id}; controls={len(required_controls)}",
    )
    return result
