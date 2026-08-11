"""Strict validation engine for AutoFix patch candidates.

Public API
----------
``run_strict_validation(language, original_code, modified_code, diff, finding,
                        exploit_context, intent_bounds, *, sandbox_runner,
                        probe_context, evidence_summary)``

Backward compatibility
----------------------
The first seven positional/keyword arguments are unchanged.  ``engine.py``
calls this function without the new keyword-only parameters and continues to
work without modification.

D2-T2 extension — optional probe parameters
--------------------------------------------
``sandbox_runner``
    A ``SandboxRunner`` instance.  When ``None`` (default), the runner is
    built from ``AUTOFIX_SANDBOX_RUNNER`` (default: ``NoopSandboxRunner``).

``probe_context``
    A ``ProbeContext`` with file paths, route hints, finding, and optional
    ``evidence_summary``.  When ``None``, a minimal context is built from
    the available ``exploit_context`` and ``finding`` data.

``evidence_summary``
    Optional structured evidence object from a future Context Graph / KG
    layer.  Injected into ``probe_context.evidence_summary`` without
    importing KG modules.  Pass ``None`` when unavailable.

Probe results are attached to ``ValidationResults.exploit_probe_results``.
Probe errors are stored as ``ValidationResults.validator_warnings``.
The ``exploit_replay`` status can only be downgraded by probes (never
upgraded), so existing callers observe conservative behaviour.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

from project_analysis.Auto.models import ValidationResults
from project_analysis.Auto.v2_models import ExploitContext, ExploitReplayStatus, ExploitValidation
from project_analysis.Auto.validators.config import (
    exploit_replay_enabled,
    fail_on_probe_error,
    get_sandbox_runner_name,
)
from project_analysis.Auto.validators.diff_consistency import check_diff_consistency
from project_analysis.Auto.validators.exploit_replay import (
    run_exploit_replay_validation,
    run_probe_based_exploit_replay,
)
from project_analysis.Auto.validators.invariants_check import run_invariant_validation
from project_analysis.Auto.validators.patch_safety import run_patch_safety_validation
from project_analysis.Auto.validators.probes.base import ProbeContext
from project_analysis.Auto.validators.probes.registry import get_configured_probes
from project_analysis.Auto.validators.sandbox import SandboxRunner, get_sandbox_runner
from project_analysis.Auto.validators.semantic import run_semantic_validation
from project_analysis.Auto.validators.static import run_static_validation
from project_analysis.Auto.validators.syntax import run_syntax_validation


def run_strict_validation(
    language: str,
    original_code: str,
    modified_code: str,
    diff: str,
    finding: dict,
    exploit_context: ExploitContext | None = None,
    intent_bounds: str = "pass",
    *,
    sandbox_runner: SandboxRunner | None = None,
    probe_context: ProbeContext | None = None,
    evidence_summary: Any | None = None,
) -> tuple[ValidationResults, ExploitValidation]:
    """Run all strict validators and return ``(ValidationResults, ExploitValidation)``.

    All positional/keyword parameters up to ``intent_bounds`` are identical to
    the original signature so existing callers require no changes.

    The three new keyword-only parameters (``sandbox_runner``, ``probe_context``,
    ``evidence_summary``) are all optional and default to ``None``.  When not
    supplied, safe defaults are derived from env configuration.
    """
    dc_status = check_diff_consistency(
        original_code=original_code,
        modified_code=modified_code,
        diff=diff,
    )
    if intent_bounds == "fail" or dc_status == "fail":
        return (
            ValidationResults(
                syntax="fail",
                static="fail",
                semantic="fail",
                safe=False,
                exploit_replay="fail",
                invariants="fail",
                diff_consistency=dc_status,
                intent_bounds="fail" if intent_bounds == "fail" else intent_bounds,
            ),
            ExploitValidation(status=ExploitReplayStatus.NOT_BLOCKED, confidence=0.12),
        )

    # run_syntax_validation now returns "pass" | "fail" | "tool_unavailable".
    # "tool_unavailable" is treated as a soft pass here so the patch reaches tiering,
    # where evaluator.py caps the tier at Tier 2 (not Tier 3).
    syntax_status = run_syntax_validation(language, modified_code)
    static_ok = run_static_validation(language, original_code, modified_code)
    required_symbols = finding.get("required_symbols") or []
    semantic_ok = run_semantic_validation(
        language=language,
        original_code=original_code,
        modified_code=modified_code,
        required_symbols=required_symbols,
    )
    safe_ok = run_patch_safety_validation(diff=diff, finding=finding)

    # --- Exploit replay: regex heuristic + optional probes ---
    probe_results_list: list[dict[str, Any]] = []
    sandbox_meta: dict[str, Any] = {}
    warnings_list: list[str] = []

    if exploit_replay_enabled():
        runner = sandbox_runner if sandbox_runner is not None else _build_sandbox_runner()
        ctx = _build_probe_context(
            finding=finding,
            exploit_context=exploit_context,
            probe_context=probe_context,
            evidence_summary=evidence_summary,
        )
        probes = get_configured_probes()

        er_status, ev, probe_results_list = run_probe_based_exploit_replay(
            exploit_context=exploit_context,
            diff=diff,
            original_code=original_code,
            modified_code=modified_code,
            probe_context=ctx,
            sandbox=runner,
            probes=probes,
            fail_on_probe_error=fail_on_probe_error(),
        )

        # Collect any error-status probe results as warnings when not fail-closed
        for pr in probe_results_list:
            if pr.get("status") == "error":
                warnings_list.append(f"probe_error:{pr.get('probe_name', 'unknown')}:{pr.get('detail', '')}")

        try:
            sandbox_meta = runner.health()
        except Exception as exc:
            warnings_list.append(f"sandbox_health_error:{exc}")
            sandbox_meta = {}
    else:
        er_status, ev = run_exploit_replay_validation(
            exploit_context=exploit_context,
            diff=diff,
            original_code=original_code,
            modified_code=modified_code,
        )

    inv_status = run_invariant_validation(
        original_code=original_code,
        modified_code=modified_code,
        diff=diff,
        finding=finding,
    )
    results = ValidationResults(
        syntax=syntax_status,
        static="pass" if static_ok else "fail",
        semantic="pass" if semantic_ok else "fail",
        safe=safe_ok,
        exploit_replay=er_status,
        invariants=inv_status,
        diff_consistency=dc_status,
        intent_bounds=intent_bounds,
        exploit_probe_results=tuple(probe_results_list),
        sandbox_metadata=sandbox_meta,
        validator_warnings=tuple(warnings_list),
    )
    return results, ev


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _build_sandbox_runner() -> SandboxRunner:
    """Build a SandboxRunner from env config, falling back to Noop on error."""
    try:
        name = get_sandbox_runner_name()
        return get_sandbox_runner(name)
    except Exception:
        from project_analysis.Auto.validators.sandbox import NoopSandboxRunner

        return NoopSandboxRunner()


def _build_probe_context(
    finding: dict,
    exploit_context: ExploitContext | None,
    probe_context: ProbeContext | None,
    evidence_summary: Any | None,
) -> ProbeContext:
    """Return a ProbeContext, building a minimal default when none is provided."""
    if probe_context is not None:
        if evidence_summary is not None:
            return dataclasses.replace(probe_context, evidence_summary=evidence_summary)
        return probe_context

    route_hint: str | None = None
    entrypoint_hint: str | None = None
    if exploit_context is not None:
        entry = str(exploit_context.entry_point or "").strip()
        if entry and entry.lower() not in ("", "unknown"):
            entrypoint_hint = entry

    return ProbeContext(
        repo_root=Path.cwd(),
        source_file=None,
        patched_file=None,
        finding=finding if isinstance(finding, dict) else None,
        exploit_context=exploit_context,
        route_hint=route_hint,
        entrypoint_hint=entrypoint_hint,
        evidence_summary=evidence_summary,
    )
