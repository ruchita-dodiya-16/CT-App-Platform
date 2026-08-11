"""Orchestrator for the ``secure_graph_review`` MCP tool.

High-level flow
---------------

1. Validate the inline file payload against the per-tool caps.
2. Build a :class:`VirtualRepo` from the supplied ``[{path, content}, ...]``
   list and run the multi-language indexer.
3. Execute the deterministic detector catalog on the resulting graph.
4. Apply the shared triage + FP suppression + PERIL scoring stages.
5. Sort surviving findings by PERIL total (desc) and take the top N for
   per-finding LLM verification using ``secure_graph_verifier``.
6. Merge LLM verdicts back in, drop confirmed false positives, and emit the
   final verdict + suggested revision.

The service is deliberately close in shape to
``run_secure_diff_review`` so both tools can share context loading,
PERIL scoring, FP suppression, and the suggested-patterns library.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Literal, Optional, TypedDict

from policy_intelligence.agent_json import run_json_agent
from policy_intelligence.sdk_runner import get_token_usage, reset_token_usage
from pydantic import ValidationError

from services.mcp_security.brain_context import (
    fetch_for_intent as fetch_brain_context,
    public_summary as brain_public_summary,
)
from services.mcp_security.context_store import get as get_context
from services.mcp_security.decision_store import suppression_mask
from services.mcp_security.errors import (
    MCP_SECURITY_GRAPH_MAX_FILE_BYTES,
    MCP_SECURITY_GRAPH_MAX_FILES,
    MCP_SECURITY_GRAPH_MAX_LLM_CALLS,
    MCP_SECURITY_GRAPH_MAX_TOTAL_BYTES,
    MCP_SECURITY_GRAPH_SLICE_BUDGET_BYTES,
    ContextNotFoundError,
    CrossTenantAccessError,
    GraphReviewInputTooLargeError,
    LLMContractValidationError,
)
from services.mcp_security.fp_suppression import suppress
from services.mcp_security.graph_review.detector import DetectedFinding, run_detectors
from services.mcp_security.graph_review.indexer import VirtualRepo, index_virtual_repo
from services.mcp_security.graph_review.subgraph import (
    build_slice,
    render_slice_for_prompt,
)
from services.mcp_security.llm_contracts import GraphVerifierOutput
from services.mcp_security.peril import score, verdict_from_total
from services.mcp_security.rules_merger import _UNIVERSAL_CONTROLS
from services.mcp_security.suggested_patterns import lookup
from services.mcp_security.triage import evaluate

_logger = logging.getLogger(__name__)


# Max LLM verifier calls running in parallel. The verifier is network-bound
# (Anthropic API), so concurrency overlaps the request waits rather than
# consuming CPU. Kept as a module constant (no env var) and deliberately
# modest to stay well under provider rate limits.
_LLM_CONCURRENCY = 5


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


Verdict = Literal["block", "warn", "ok"]


# ──────────────────────────────────────────────────────────────────────
# category → controls / ask strings (kept in sync with diff_review_service)
# ──────────────────────────────────────────────────────────────────────
_CATEGORY_TO_CONTROLS: dict[str, list[str]] = {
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
_CATEGORY_TO_ASK: dict[str, str] = {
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


# ──────────────────────────────────────────────────────────────────────
# result shape
# ──────────────────────────────────────────────────────────────────────


class GraphFindingOut(TypedDict):
    rule_id: str
    category: str
    severity: str
    where: str
    peril: dict
    ask: str
    triage_leaf: str
    rationale_short: str
    trace: str
    missing_control: str
    verdict: str
    confidence: float
    reasoning: str
    suggested_fix: str
    evidence_nodes: list[str]
    llm_used: bool
    llm_error: Optional[str]


class GraphReviewResult(TypedDict, total=False):
    verdict: Verdict
    reason: str
    findings: list[GraphFindingOut]
    suggested_revision: str
    context_id: Optional[str]
    stats: dict[str, int]
    # Plan §5 — secure_graph_review now ships a Brain context summary on
    # every response so the IDE agent sees the org-specific signal
    # without a second tool call.
    brain_context: dict


# ──────────────────────────────────────────────────────────────────────
# helpers
# ──────────────────────────────────────────────────────────────────────


def _load_context(
    org_id: Optional[int],
    project_id: Optional[int],
    context_id: Optional[str],
) -> tuple[list[str], list[str], dict, Optional[str]]:
    if not context_id:
        return list(_UNIVERSAL_CONTROLS), [], {}, None
    try:
        record = get_context(
            context_id,
            org_id=org_id or 0,
            zero_config=org_id is None,
        )
        return (
            list(record["required_controls"]),
            list(record["project_rules"].get("required_controls", [])),
            dict(record["repo_signals"]),
            context_id,
        )
    except (ContextNotFoundError, CrossTenantAccessError):
        return list(_UNIVERSAL_CONTROLS), [], {}, None


def _validate_input(files: list[dict[str, str]]) -> None:
    if len(files) > MCP_SECURITY_GRAPH_MAX_FILES:
        raise GraphReviewInputTooLargeError(
            reason="too_many_files",
            limit=MCP_SECURITY_GRAPH_MAX_FILES,
            observed=len(files),
        )
    total = 0
    for entry in files:
        content = str(entry.get("content", ""))
        size = len(content.encode("utf-8", errors="replace"))
        if size > MCP_SECURITY_GRAPH_MAX_FILE_BYTES:
            raise GraphReviewInputTooLargeError(
                reason="file_too_large",
                limit=MCP_SECURITY_GRAPH_MAX_FILE_BYTES,
                observed=size,
            )
        total += size
    if total > MCP_SECURITY_GRAPH_MAX_TOTAL_BYTES:
        raise GraphReviewInputTooLargeError(
            reason="total_bytes_exceeded",
            limit=MCP_SECURITY_GRAPH_MAX_TOTAL_BYTES,
            observed=total,
        )


def _synthesize_pre_scan(finding: DetectedFinding, repo_signals: dict) -> dict:
    """Fake pre-scan signals so the shared triage tree can classify.

    Graph findings have no diff; every detector hit is a live-code finding by
    construction (rules require real graph signal, not patterns-on-patches),
    so we present them to triage as production-reachable TPs with any
    applicable input source marked as user-controlled. The deterministic
    suppression + PERIL layers are responsible for any further filtering.
    """
    return {
        "production_reachable": True,
        "dead_code": False,
        "user_controlled_input": True,
        "mitigations_present": False,
        "business_accepted": False,
        "framework_hint": repo_signals.get("framework_hint", "unknown"),
    }


def _triage_graph_finding(
    finding: DetectedFinding,
    repo_signals: dict,
) -> dict:
    pre_scan = _synthesize_pre_scan(finding, repo_signals)
    triage_result = evaluate(
        {
            "category": finding.category,
            "where": finding.where,
            "pre_scan_signals": pre_scan,
            "repo_signals": repo_signals,
            "e8_signals": {},
            "is_production_critical": str(
                repo_signals.get("runtime_critical", ""),
            ).lower()
            == "true",
        }
    )
    return {"triage": triage_result, "pre_scan_signals": pre_scan}


def _prepare_for_suppression(
    finding: DetectedFinding,
    pre_scan_signals: dict,
) -> dict:
    return {
        "category": finding.category,
        "where": finding.where,
        "rationale_short": finding.finding.description[:200],
        "evidence_lines": [finding.location.start] if finding.location.start else [],
        "pre_scan_signals": pre_scan_signals,
    }


def _verify_finding_with_llm(
    *,
    finding: DetectedFinding,
    graph,
    repo: VirtualRepo,
    org_id: Optional[int],
    budget_bytes: int,
) -> tuple[Optional[GraphVerifierOutput], Optional[str], Optional[dict[str, Any]]]:
    reset_token_usage()
    slice_ = build_slice(
        finding=finding,
        graph=graph,
        repo=repo,
        byte_budget=budget_bytes,
    )
    prompt_text = render_slice_for_prompt(slice_)
    payload: dict[str, Any] = {
        "rule_id": finding.rule_id,
        "rule_name": finding.spec.rule_name,
        "category": finding.category,
        "severity": finding.spec.severity.value,
        "description": finding.finding.description,
        "missing_control": finding.spec.missing_control,
        "trace": slice_.trace,
        "subgraph_text": prompt_text,
    }
    try:
        raw = run_json_agent(
            agent_key="secure_graph_verifier",
            user_message=json.dumps(payload, ensure_ascii=False),
            org_id=str(org_id) if org_id else None,
        )
    except Exception as exc:  # noqa: BLE001 — LLM failures must not kill the scan
        _logger.warning(
            "mcp_security.graph_review.llm_fallback rule_id=%s error_class=%s",
            finding.rule_id,
            exc.__class__.__name__,
        )
        return None, exc.__class__.__name__, get_token_usage()
    try:
        verdict = GraphVerifierOutput.model_validate(raw)
    except ValidationError as exc:
        raise LLMContractValidationError(
            "secure_graph_verifier",
            exc.errors(),
        ) from exc
    return verdict, None, get_token_usage()


def _verify_findings_concurrently(
    *,
    findings: list[DetectedFinding],
    graph,
    repo: VirtualRepo,
    org_id: Optional[int],
    budget_bytes: int,
    max_workers: int = _LLM_CONCURRENCY,
) -> list[tuple[Optional[GraphVerifierOutput], Optional[str], Optional[dict[str, Any]]]]:
    """Run :func:`_verify_finding_with_llm` across ``findings`` in parallel.

    Each verifier call is an independent network round-trip to Anthropic, so
    we overlap them with a small thread pool to collapse total wall time
    from ``N × per_call_latency`` to ``ceil(N / max_workers) × per_call_latency``.

    Results are returned in the same order as the input list so downstream
    PERIL ordering is preserved. Per-call failures are already swallowed
    inside ``_verify_finding_with_llm`` (returning ``(None, error_class,
    token_usage)``); ``LLMContractValidationError`` from one task still
    propagates.
    """
    total = len(findings)
    results: list[tuple[Optional[GraphVerifierOutput], Optional[str], Optional[dict[str, Any]]]] = [
        (None, None, None)
    ] * total
    if total == 0:
        return results

    workers = max(1, min(max_workers, total))
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=workers,
        thread_name_prefix="graph-llm",
    ) as executor:
        future_to_idx = {
            executor.submit(
                _verify_finding_with_llm,
                finding=finding,
                graph=graph,
                repo=repo,
                org_id=org_id,
                budget_bytes=budget_bytes,
            ): idx
            for idx, finding in enumerate(findings)
        }
        for future in concurrent.futures.as_completed(future_to_idx):
            idx = future_to_idx[future]
            results[idx] = future.result()
    return results


def _merge_token_usage(usages: list[dict[str, Any] | None]) -> dict[str, Any] | None:
    merged: dict[str, Any] | None = None
    for usage in usages:
        if not usage:
            continue
        if merged is None:
            merged = {"model_id": usage.get("model_id"), "input_tokens": 0, "output_tokens": 0}
        if usage.get("model_id"):
            merged["model_id"] = usage.get("model_id")
        merged["input_tokens"] = int(merged.get("input_tokens") or 0) + int(usage.get("input_tokens") or 0)
        merged["output_tokens"] = int(merged.get("output_tokens") or 0) + int(usage.get("output_tokens") or 0)
    return merged


def _sort_by_peril(
    scored: list[tuple[DetectedFinding, dict, dict]],
) -> list[tuple[DetectedFinding, dict, dict]]:
    def _key(item: tuple[DetectedFinding, dict, dict]) -> tuple[int, int, str]:
        _, _, peril_value = item
        severity_weight = {"high": 2, "medium": 1, "low": 0}.get(
            item[0].spec.severity.value,
            0,
        )
        return (-int(peril_value["total"]), -severity_weight, item[0].rule_id)

    return sorted(scored, key=_key)


def _collapse_duplicates(
    scored: list[tuple[DetectedFinding, dict, dict]],
) -> list[tuple[DetectedFinding, dict, dict]]:
    """Dedup on ``(rule_id, where)`` keeping the highest-PERIL entry.

    The detector can emit multiple findings for the same rule+location when
    a single handler has several sinks (e.g. same tainted path reaches both
    the local data-store stub and the cross-file one). The LLM verifier only
    needs to see the strongest instance.
    """
    best: dict[tuple[str, str], tuple[DetectedFinding, dict, dict]] = {}
    for finding, pre_scan, peril_value in scored:
        key = (finding.rule_id, finding.where)
        existing = best.get(key)
        if existing is None or peril_value["total"] > existing[2]["total"]:
            best[key] = (finding, pre_scan, peril_value)
    return sorted(best.values(), key=lambda item: (-item[2]["total"], item[0].rule_id))


# ──────────────────────────────────────────────────────────────────────
# public entry point
# ──────────────────────────────────────────────────────────────────────


def run_secure_graph_review(
    *,
    user_id: int,
    org_id: Optional[int],
    project_id: Optional[int],
    files: list[dict[str, str]],
    context_id: Optional[str],
    llm_enabled: Optional[bool] = None,
    max_llm_calls: Optional[int] = None,
    slice_budget_bytes: Optional[int] = None,
) -> GraphReviewResult:
    _logger.info(
        "mcp_security.graph_review.entry org_id=%s project_id=%s user_id=%s files=%s",
        org_id,
        project_id,
        user_id,
        len(files or []),
    )
    started = _utcnow()
    reset_token_usage()

    _validate_input(list(files or []))
    repo = VirtualRepo.from_iter(list(files or []))
    if not repo.relpaths():
        return {
            "verdict": "ok",
            "reason": "no_supported_files",
            "findings": [],
            "suggested_revision": "",
            "context_id": context_id,
            "stats": {"detected": 0, "after_triage": 0, "after_suppress": 0, "llm_calls": 0},
            "brain_context": brain_public_summary({}),
        }

    required_controls, project_rules, repo_signals, resolved_context_id = _load_context(
        org_id,
        project_id,
        context_id,
    )

    # Plan §5 — fetch Brain context for the file set so the response
    # carries org-specific signal (security architecture rules, patterns,
    # data classifications) the IDE agent can cite. Best-effort: the
    # helper enforces its own timeout and never raises into the caller.
    repo_full_name = repo_signals.get("repo_full_name") or repo_signals.get("repo")
    brain_summary = fetch_brain_context(
        org_id=org_id,
        repo=repo_full_name,
        files=list(repo.relpaths())[:32],
        query=None,
        user_id=user_id,
    )

    index_result = index_virtual_repo(repo=repo, repo_id=f"mcp-{user_id}")
    raw_detections = run_detectors(graph=index_result.merged, repo=repo)

    triaged: list[tuple[DetectedFinding, dict]] = []
    for finding in raw_detections:
        info = _triage_graph_finding(finding, repo_signals)
        if not info["triage"]["keep"]:
            continue
        triaged.append((finding, info["pre_scan_signals"]))

    if triaged:
        candidates = [_prepare_for_suppression(finding, pre_scan) for finding, pre_scan in triaged]
        filtered_raw = suppress(
            candidates=candidates,
            decisions_mask=suppression_mask(
                org_id=org_id or 0,
                project_id=project_id,
                zero_config=org_id is None,
            ),
            repo_signals=repo_signals,
        )
        kept_keys = {(c["category"], c["where"]) for c in filtered_raw}
        survived = [(f, pre) for f, pre in triaged if (f.category, f.where) in kept_keys]
    else:
        survived = []

    scored: list[tuple[DetectedFinding, dict, dict]] = []
    for finding, pre_scan in survived:
        peril_value = score(
            category=finding.category,
            pre_scan_signals=pre_scan,
            repo_signals=repo_signals,
            is_production_critical=str(
                repo_signals.get("runtime_critical", ""),
            ).lower()
            == "true",
        )
        if verdict_from_total(peril_value["total"]) == "drop":
            continue
        scored.append((finding, pre_scan, peril_value))

    scored = _sort_by_peril(scored)
    scored = _collapse_duplicates(scored)

    enable_llm = bool(
        llm_enabled
        if llm_enabled is not None
        else os.getenv("MCP_SECURITY_V1_ENABLED", "").lower() in ("1", "true", "yes")
    )
    call_cap = max_llm_calls if max_llm_calls is not None else MCP_SECURITY_GRAPH_MAX_LLM_CALLS
    slice_budget = slice_budget_bytes if slice_budget_bytes is not None else MCP_SECURITY_GRAPH_SLICE_BUDGET_BYTES

    findings: list[GraphFindingOut] = []
    llm_calls = 0

    # Run the verifier on the top ``call_cap`` findings in parallel. The
    # remainder fall through as deterministic ``uncertain`` entries. Order
    # of ``scored`` is preserved so PERIL-sorted emission is unchanged.
    llm_results: list[tuple[Optional[GraphVerifierOutput], Optional[str], Optional[dict[str, Any]]]] = [
        (None, None, None)
    ] * len(scored)
    if enable_llm and scored:
        verify_count = min(len(scored), call_cap)
        if verify_count > 0:
            verified = _verify_findings_concurrently(
                findings=[item[0] for item in scored[:verify_count]],
                graph=index_result.merged,
                repo=repo,
                org_id=org_id,
                budget_bytes=slice_budget,
            )
            for i, pair in enumerate(verified):
                llm_results[i] = pair
            llm_calls = verify_count

    for (finding, _, peril_value), (llm_verdict, llm_error, _token_usage) in zip(
        scored,
        llm_results,
    ):
        if llm_verdict is not None and llm_verdict.verdict == "false_positive":
            continue

        if llm_verdict is not None:
            verdict_label = llm_verdict.verdict
            confidence = llm_verdict.confidence
            reasoning = llm_verdict.reasoning
            suggested_fix = llm_verdict.suggested_fix or finding.spec.recommended_fix
            evidence_nodes = list(llm_verdict.evidence_nodes)
        else:
            verdict_label = "uncertain"
            confidence = 0.0
            reasoning = finding.finding.description
            suggested_fix = finding.spec.recommended_fix
            evidence_nodes = [finding.finding.source_node, finding.finding.sink_node]

        findings.append(
            {
                "rule_id": finding.rule_id,
                "category": finding.category,
                "severity": finding.spec.severity.value,
                "where": finding.where,
                "peril": peril_value,
                "ask": _CATEGORY_TO_ASK.get(finding.category, ""),
                "triage_leaf": "tp",
                "rationale_short": finding.finding.description[:200],
                "trace": _render_trace(finding, index_result.merged),
                "missing_control": finding.spec.missing_control,
                "verdict": verdict_label,
                "confidence": confidence,
                "reasoning": reasoning,
                "suggested_fix": suggested_fix,
                "evidence_nodes": evidence_nodes,
                "llm_used": llm_verdict is not None,
                "llm_error": llm_error,
            }
        )

    verdict: Verdict = "ok"
    if any(verdict_from_total(f["peril"]["total"]) == "block" for f in findings):
        verdict = "block"
    elif any(verdict_from_total(f["peril"]["total"]) == "warn" for f in findings):
        verdict = "warn"

    derived_controls = list(
        dict.fromkeys(
            control_id for finding in findings for control_id in _CATEGORY_TO_CONTROLS.get(finding["category"], [])
        )
    )
    framework_hint = repo_signals.get("framework_hint", "")
    suggested_revision = lookup(
        control_ids=derived_controls,
        framework_hint=framework_hint if framework_hint and framework_hint != "unknown" else None,
    )

    stats = {
        "detected": len(raw_detections),
        "after_triage": len(triaged),
        "after_suppress": len(scored),
        "llm_calls": llm_calls,
        "files_indexed": len(repo.relpaths()),
    }

    latency_ms = int((_utcnow() - started).total_seconds() * 1000)
    _logger.info(
        "mcp_security.graph_review.exit org_id=%s project_id=%s latency_ms=%s result_summary=%s",
        org_id,
        project_id,
        latency_ms,
        f"verdict={verdict}; findings={len(findings)}; llm_calls={llm_calls}",
    )

    result: GraphReviewResult = {
        "verdict": verdict,
        "reason": "",
        "findings": findings,
        "suggested_revision": suggested_revision,
        "context_id": resolved_context_id,
        "stats": stats,
        "brain_context": brain_public_summary(brain_summary or {}),
    }
    usage = _merge_token_usage([entry[2] for entry in llm_results]) or get_token_usage()
    if usage:
        result["_token_usage"] = usage
    return result


def _render_trace(finding: DetectedFinding, graph) -> str:
    """Lightweight trace string without rebuilding the full slice."""
    parts: list[str] = []
    for nid in finding.finding.path[:6]:
        if nid.startswith("file:"):
            parts.append(nid)
            continue
        node = graph.get_node(nid)
        if node is None:
            parts.append(f"?{nid}")
            continue
        label = f"{node.type.value}:{node.name}"
        if node.file_path and node.start_line:
            label += f" @ {node.file_path}:{node.start_line}"
        parts.append(label)
    return " → ".join(parts)


__all__ = ["GraphFindingOut", "GraphReviewResult", "run_secure_graph_review"]
