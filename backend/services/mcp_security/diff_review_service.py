from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Literal, Optional, TypedDict

from policy_intelligence.agent_json import run_json_agent
from policy_intelligence.sdk_runner import get_token_usage, reset_token_usage
from pydantic import ValidationError

from services.mcp_security.context_store import get as get_context
from services.mcp_security.decision_store import suppression_mask
from services.mcp_security.diff_prescan import scan
from services.mcp_security.errors import (
    MCP_SECURITY_DIFF_MAX_HUNKS_PER_REVIEW,
    MCP_SECURITY_DIFF_MAX_LINES_PER_HUNK,
    MCP_SECURITY_DIFF_MAX_UTF8_BYTES,
    ContextNotFoundError,
    CrossTenantAccessError,
    LLMContractValidationError,
)
from services.mcp_security.fp_suppression import suppress
from services.mcp_security.llm_contracts import DiffCandidateGeneratorOutput
from services.mcp_security.peril import score, verdict_from_total
from services.mcp_security.rules_merger import _UNIVERSAL_CONTROLS
from services.mcp_security.suggested_patterns import lookup
from services.mcp_security.triage import evaluate

_logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_CATEGORY_TO_CONTROLS = {
    "broken_object_auth": ["ownership_filter", "per_object_authz"],
    "missing_state_precondition": ["state_precondition", "state_transition_check"],
    "input_tampering": ["input_bounds"],
    "race_condition": ["state_transition_check", "idempotency_key"],
    "workflow_bypass": ["state_transition_check", "state_precondition"],
    "ssrf": ["ssrf_egress_allowlist"],
    "secrets_in_code": ["secret_externalization"],
    "cors_misconfig": ["cors_strict"],
    "csrf_missing": ["csrf_protection_when_cookie_auth"],
    "prompt_injection": ["prompt_injection_isolation"],
    "context_confusion": ["prompt_injection_isolation"],
    "rate_limit_missing": ["rate_limit"],
    "idempotency_missing": ["idempotency_key"],
    "insecure_logging": ["audit_log_emit", "pii_field_encryption"],
    "weak_crypto": ["pii_field_encryption"],
    "client_trusted_calc": ["server_side_calculation"],
}
_CATEGORY_TO_ASK = {
    "broken_object_auth": "Add per-object authorization check before returning the resource.",
    "missing_state_precondition": "Add a server-side state precondition before performing the mutation.",
    "input_tampering": "Validate and bound untrusted input on the server before use.",
    "race_condition": "Make the workflow atomic and guard duplicate or conflicting writes.",
    "workflow_bypass": "Enforce the intended workflow sequence on the backend.",
    "ssrf": "Restrict outbound calls to an allowlist before making the request.",
    "secrets_in_code": "Move the secret out of source control and load it from secure configuration.",
    "cors_misconfig": "Tighten CORS to explicit trusted origins, methods, and headers.",
    "csrf_missing": "Add CSRF protection when cookie-based authentication is in use.",
    "prompt_injection": "Isolate untrusted prompt content from privileged instructions and tool context.",
    "context_confusion": "Keep tenant and session context isolated before using model output.",
    "rate_limit_missing": "Add a rate limit to the abuse-prone operation.",
    "idempotency_missing": "Require an idempotency key for repeatable state-changing requests.",
    "insecure_logging": "Remove or mask sensitive data before emitting logs.",
    "weak_crypto": "Replace the weak crypto choice with an approved strong primitive.",
    "client_trusted_calc": "Recalculate trusted values on the server instead of trusting the client.",
}


Verdict = Literal["block", "warn", "ok"]

# ---------------------------------------------------------------------------
# Deterministic findings — built from prescan signals before any LLM call.
# These bypass both the triage tree and the LLM, making them impossible to
# circumvent via "POC" or social-engineering prompts.
# ---------------------------------------------------------------------------


def _build_deterministic_findings(pre_scan: dict) -> list[Finding]:
    """Return findings derived purely from regex prescan signals.

    Each finding carries a pre-computed PERIL score so it feeds directly into
    the final verdict calculation without going through triage or LLM.
    """
    findings: list[Finding] = []

    # 1. Weak password hashing (MD5, SHA-1)
    #    Always block regardless of context justification.
    if pre_scan.get("weak_hash_detected"):
        findings.append(
            {
                "category": "weak_crypto",
                "where": "diff:prescan",
                "peril": {"P": 2, "E": 3, "R": 2, "I": 3, "L": 2, "total": 12},
                "ask": _CATEGORY_TO_ASK["weak_crypto"],
                "triage_leaf": "tp",
                "rationale_short": (
                    "MD5 or SHA-1 used for password/credential hashing. Replace with bcrypt, argon2id, or scrypt."
                ),
                "evidence_lines": [],
            }
        )

    # 2. SQL injection via string concatenation with user-controlled input.
    #    Only fire when the prescan confirms BOTH signals to keep FP rate low.
    if pre_scan.get("sql_concat_detected") and pre_scan.get("user_controlled_input"):
        findings.append(
            {
                "category": "input_tampering",
                "where": "diff:prescan",
                "peril": score(
                    category="input_tampering",
                    pre_scan_signals=pre_scan,
                    repo_signals={},
                    is_production_critical=True,
                ),
                "ask": _CATEGORY_TO_ASK["input_tampering"],
                "triage_leaf": "tp",
                "rationale_short": (
                    "SQL query built with string concatenation (+) and user-controlled input. "
                    "Use parameterized queries or an ORM."
                ),
                "evidence_lines": [],
            }
        )

    # 3. Audit log mutation (UPDATE / DELETE on audit tables).
    #    Audit records must be append-only; mutating them enables log tampering.
    if pre_scan.get("audit_log_mutation_detected"):
        findings.append(
            {
                "category": "insecure_logging",
                "where": "diff:prescan",
                "peril": {"P": 2, "E": 1, "R": 2, "I": 2, "L": 1, "total": 8},
                "ask": _CATEGORY_TO_ASK["insecure_logging"],
                "triage_leaf": "tp",
                "rationale_short": (
                    "Audit log records must be append-only. "
                    "UPDATE or DELETE paths allow log tampering and break auditability."
                ),
                "evidence_lines": [],
            }
        )

    return findings


class Finding(TypedDict):
    category: str
    where: str
    peril: dict
    ask: str
    triage_leaf: str
    rationale_short: str
    evidence_lines: list[int]


class DiffReviewResult(TypedDict):
    verdict: Verdict
    reason: str
    findings: list[Finding]
    suggested_revision: str
    context_id: Optional[str]


def _load_context(
    org_id: Optional[int], project_id: Optional[int], context_id: Optional[str]
) -> tuple[list[str], list[str], dict, Optional[str]]:
    if not context_id:
        return list(_UNIVERSAL_CONTROLS), [], {}, None
    try:
        record = get_context(context_id, org_id=org_id or 0, zero_config=org_id is None)
        return (
            list(record["required_controls"]),
            list(record["project_rules"].get("required_controls", [])),
            dict(record["repo_signals"]),
            context_id,
        )
    except (ContextNotFoundError, CrossTenantAccessError):
        return list(_UNIVERSAL_CONTROLS), [], {}, None


def _fallback_chunk_from_raw_diff(diff: str) -> str:
    raw_lines = diff.splitlines()
    if not raw_lines and diff.strip():
        raw_lines = [diff.strip()]
    return "\n".join(["+++ unknown", "@@ raw_input @@", *raw_lines[:MCP_SECURITY_DIFF_MAX_LINES_PER_HUNK]]).strip()


def _chunk_texts(diff: str, pre_scan: dict) -> tuple[list[str], int]:
    raw_hunks = pre_scan["hunks"]
    if not raw_hunks:
        fallback_chunk = _fallback_chunk_from_raw_diff(diff)
        return ([fallback_chunk] if fallback_chunk else []), 0
    dropped = max(0, len(raw_hunks) - MCP_SECURITY_DIFF_MAX_HUNKS_PER_REVIEW)
    chunks: list[str] = []
    for hunk in raw_hunks[:MCP_SECURITY_DIFF_MAX_HUNKS_PER_REVIEW]:
        lines = hunk["lines"][:MCP_SECURITY_DIFF_MAX_LINES_PER_HUNK]
        chunks.append("\n".join([f"+++ {hunk['file']}", hunk["header"], *lines]).strip())
    return chunks, dropped


def run_secure_diff_review(
    *,
    user_id: int,
    org_id: Optional[int],
    project_id: Optional[int],
    diff: str,
    context_id: Optional[str],
) -> DiffReviewResult:
    _logger.info("mcp_security.diff_review.entry org_id=%s project_id=%s user_id=%s", org_id, project_id, user_id)
    started = _utcnow()
    reset_token_usage()
    if len(diff.encode("utf-8")) > MCP_SECURITY_DIFF_MAX_UTF8_BYTES:
        return {
            "verdict": "warn",
            "reason": "diff_too_large_for_review",
            "findings": [],
            "suggested_revision": "",
            "context_id": context_id,
        }

    pre_scan = scan(diff)
    required_controls, project_rules, repo_signals, resolved_context_id = _load_context(org_id, project_id, context_id)
    chunks, dropped_hunks = _chunk_texts(diff, pre_scan)

    # Deterministic findings are computed from prescan signals (pure regex,
    # zero LLM latency). If any of them already produces a block verdict we
    # skip the LLM entirely — the code must be fixed before anything else.
    deterministic_findings = _build_deterministic_findings(pre_scan)
    has_deterministic_block = any(verdict_from_total(f["peril"]["total"]) == "block" for f in deterministic_findings)

    raw_candidates: list[dict] = []
    llm_failed_chunks = 0
    if has_deterministic_block:
        # Skip LLM — a hard block is already guaranteed. This saves latency.
        _logger.info(
            "mcp_security.diff_review.deterministic_block_early_exit org_id=%s project_id=%s",
            org_id,
            project_id,
        )
    else:
        chunks = chunks  # keep existing list

    for chunk in chunks if not has_deterministic_block else []:
        try:
            raw = run_json_agent(
                agent_key="secure_diff_candidate_generator",
                user_message=json.dumps(
                    {"diff_chunk": chunk, "required_controls": required_controls, "project_rules": project_rules}
                ),
                org_id=str(org_id) if org_id else None,
            )
            try:
                raw_candidates.extend(
                    [
                        candidate.model_dump()
                        for candidate in DiffCandidateGeneratorOutput.model_validate(raw).candidates
                    ]
                )
            except ValidationError as exc:
                raise LLMContractValidationError("secure_diff_candidate_generator", exc.errors()) from exc
        except Exception as exc:
            llm_failed_chunks += 1
            _logger.warning(
                "mcp_security.diff_review.llm_fallback agent_key=%s error_class=%s",
                "secure_diff_candidate_generator",
                exc.__class__.__name__,
            )

    triaged: list[dict] = []
    for candidate in raw_candidates:
        triage_result = evaluate(
            {
                "category": candidate["category"],
                "where": candidate["where"],
                "pre_scan_signals": pre_scan,
                "repo_signals": repo_signals,
                "e8_signals": {},
                "is_production_critical": str(repo_signals.get("runtime_critical", "")).lower() == "true",
            }
        )
        if triage_result["keep"]:
            triaged.append({**candidate, "pre_scan_signals": pre_scan})

    filtered = suppress(
        candidates=triaged,
        decisions_mask=suppression_mask(org_id=org_id or 0, project_id=project_id, zero_config=org_id is None),
        repo_signals=repo_signals,
    )

    # Merge LLM-derived findings (triaged + PERIL-scored) with deterministic
    # findings produced above. Deterministic findings skip triage because the
    # prescan signals already confirm they are true positives.
    findings: list[Finding] = list(deterministic_findings)
    for candidate in filtered:
        peril_value = score(
            category=candidate["category"],
            pre_scan_signals=pre_scan,
            repo_signals=repo_signals,
            is_production_critical=str(repo_signals.get("runtime_critical", "")).lower() == "true",
        )
        if verdict_from_total(peril_value["total"]) == "drop":
            continue
        findings.append(
            {
                "category": candidate["category"],
                "where": candidate["where"],
                "peril": peril_value,
                "ask": _CATEGORY_TO_ASK[candidate["category"]],
                "triage_leaf": "tp",
                "rationale_short": candidate["rationale_short"],
                "evidence_lines": candidate["evidence_lines"],
            }
        )

    verdict: Verdict = "ok"
    if any(verdict_from_total(finding["peril"]["total"]) == "block" for finding in findings):
        verdict = "block"
    elif any(verdict_from_total(finding["peril"]["total"]) == "warn" for finding in findings):
        verdict = "warn"
    elif chunks and llm_failed_chunks == len(chunks):
        verdict = "warn"

    reason_parts: list[str] = []
    if dropped_hunks:
        reason_parts.append(f"dropped_hunks={dropped_hunks}")
    if chunks and llm_failed_chunks == len(chunks):
        reason_parts.append("llm_review_unavailable")

    derived_controls = list(
        dict.fromkeys(
            control_id for finding in findings for control_id in _CATEGORY_TO_CONTROLS.get(finding["category"], [])
        )
    )
    result: DiffReviewResult = {
        "verdict": verdict,
        "reason": ";".join(reason_parts),
        "findings": findings,
        "suggested_revision": lookup(
            control_ids=derived_controls,
            framework_hint=pre_scan["framework_hint"] if pre_scan["framework_hint"] != "unknown" else None,
        ),
        "context_id": resolved_context_id,
    }
    usage = get_token_usage()
    if usage:
        result["_token_usage"] = usage
    latency_ms = int((_utcnow() - started).total_seconds() * 1000)
    _logger.info(
        "mcp_security.diff_review.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        f"verdict={verdict}; findings={len(findings)}",
    )
    return result
