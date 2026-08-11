"""Eval runner for the AutoFix D2-T5 harness.

Responsibilities
----------------
- Run a single ``EvalCase`` through ``AutoFixEngine`` in a fully offline,
  deterministic configuration (no real apply, no LLM, no GitHub, no ZAP,
  no TruffleHog, no Dagger, no Firecracker).
- Build an ``EvalCaseResult`` from the engine output.
- Run a full eval suite and build an ``EvalReport``.

Offline guarantees
------------------
- ``enable_ai_reasoner=False`` disables all AI calls.
- ``AUTOFIX_ENABLE_AUTO_APPLY_TIER1=0`` prevents real file mutation.
- ``AUTOFIX_DRY_RUN=1`` further ensures no apply.
- ``AUTOFIX_ENABLE_PR=0`` prevents any GitHub/PR calls.
- Noop sandbox + no probes = no external tool calls.

Evidence injection
------------------
The runner supports injecting an ``EvidenceSummary`` via the
``evidence_profile`` field on ``EvalCase``.  Evidence profiles are resolved
by ``fake_services.get_evidence_profile`` without importing KG.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .contracts import (
    EvalCase,
    EvalCaseResult,
    EvalReport,
    EvalRunConfig,
)
from .corpus import copy_case_repo_to_tmp, load_finding
from .metrics import compute_metrics

# Version tag embedded in every EvalReport.
_HARNESS_VERSION = "d2-t5-eval-v1"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def run_eval_case(
    case: EvalCase,
    tmp_path: Path,
    config: EvalRunConfig | None = None,
) -> EvalCaseResult:
    """Run one eval case and return its result.

    Parameters
    ----------
    case:
        The eval case to run.
    tmp_path:
        Base temporary directory; a ``<case_id>/`` subdirectory is created
        inside it.  The original fixture files are never touched.
    config:
        Runner configuration.  Defaults to ``EvalRunConfig()`` (safe offline
        defaults).
    """
    cfg = config or EvalRunConfig()
    t0 = time.monotonic()
    try:
        result = _run_case_impl(case=case, tmp_path=tmp_path, config=cfg)
    except Exception as exc:  # noqa: BLE001
        duration_ms = int((time.monotonic() - t0) * 1000)
        return EvalCaseResult(
            case_id=case.case_id,
            status="error",
            category=case.category,
            language=case.language,
            duration_ms=duration_ms,
            errors=(str(exc),),
        )
    return result


def run_eval_suite(
    cases: list[EvalCase],
    tmp_path: Path,
    config: EvalRunConfig | None = None,
) -> EvalReport:
    """Run all eval cases and return a complete ``EvalReport``.

    Parameters
    ----------
    cases:
        Cases to run.  Typically the result of ``load_eval_cases()``.
    tmp_path:
        Base temporary directory for all case runs.
    config:
        Runner configuration.  Defaults to ``EvalRunConfig()``.
    """
    cfg = config or EvalRunConfig()
    results: list[EvalCaseResult] = []
    for case in cases:
        result = run_eval_case(case=case, tmp_path=tmp_path, config=cfg)
        results.append(result)

    metrics = compute_metrics(results)

    # Baseline comparison is performed by the caller (e.g. baseline.py).
    baseline_comparison: dict[str, Any] = {}

    # Resolve thresholds in effect for this run.
    from .baseline import DEFAULT_THRESHOLDS  # noqa: PLC0415

    active_thresholds = {**DEFAULT_THRESHOLDS, **cfg.thresholds}

    git_sha = _try_get_git_sha()

    return EvalReport(
        version=_HARNESS_VERSION,
        generated_at=datetime.now(tz=timezone.utc),
        git_sha=git_sha,
        cases=tuple(results),
        metrics=metrics,
        thresholds=active_thresholds,
        baseline_comparison=baseline_comparison,
        metadata={"config": cfg.to_dict()},
    )


# ---------------------------------------------------------------------------
# Implementation
# ---------------------------------------------------------------------------


def _run_case_impl(
    case: EvalCase,
    tmp_path: Path,
    config: EvalRunConfig,
) -> EvalCaseResult:
    """Core implementation — runs the engine and builds a result."""
    t0 = time.monotonic()

    # 1. Copy fixture files to a temporary directory.
    case_tmp = copy_case_repo_to_tmp(case, tmp_path)

    # Determine the source file path inside the temp directory.
    input_filename = case.metadata.get("input_filename", "input.js")
    source_file = case_tmp / input_filename

    if not source_file.is_file():
        return EvalCaseResult(
            case_id=case.case_id,
            status="error",
            category=case.category,
            language=case.language,
            duration_ms=int((time.monotonic() - t0) * 1000),
            errors=(f"Source file not found in temp dir: {source_file}",),
        )

    # 2. Load the finding and patch the placeholder path.
    finding = load_finding(case, source_file)

    # 3. Build engine environment (fully offline).
    env_overrides = {
        "AUTOFIX_ENABLE_AUTO_APPLY_TIER1": "0",
        "AUTOFIX_DRY_RUN": "1",
        "AUTOFIX_ENABLE_PR": "0",
        "AUTOFIX_LLM_ENABLED": "1" if config.enable_llm else "0",
        "AUTOFIX_LLM_PROVIDER": "fake" if config.use_fake_llm else os.getenv("AUTOFIX_LLM_PROVIDER", "fake"),
        "AUTOFIX_VALIDATOR_PROBES": "noop",
        "AUTOFIX_SANDBOX_RUNNER": "noop",
        # Disable exploit replay so NoopProbe status='skipped' does not
        # force safe=False and pollute validation_pass_rate in CI.
        "AUTOFIX_EXPLOIT_REPLAY_ENABLED": "0",
    }
    if config.require_test_coverage_for_tier1 is True:
        env_overrides["AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1"] = "true"
    elif config.require_test_coverage_for_tier1 is False:
        env_overrides["AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1"] = "false"

    old_env = {k: os.environ.get(k) for k in env_overrides}
    for k, v in env_overrides.items():
        os.environ[k] = v

    try:
        result_dict = _invoke_engine(
            finding=finding,
            config=config,
        )
    finally:
        # Restore original environment.
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    duration_ms = int((time.monotonic() - t0) * 1000)

    # 4. Extract result fields from engine output.
    return _build_case_result(
        case=case,
        engine_result=result_dict,
        source_file=source_file,
        duration_ms=duration_ms,
    )


def _invoke_engine(
    finding: dict[str, Any],
    config: EvalRunConfig,
) -> dict[str, Any]:
    """Invoke AutoFixEngine on a single finding and return the raw result dict."""
    from project_analysis.Auto.engine import AutoFixEngine  # noqa: PLC0415

    llm_gateway = None
    policy_evidence = None
    if config.enable_llm:
        if config.use_fake_llm:
            from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway  # noqa: PLC0415

            llm_gateway = FakeLLMGateway()
        enable_ai = True
    else:
        enable_ai = False

    if config.evidence_profile and config.evidence_profile != "stub":
        from project_analysis.Auto.tests.eval.harness.fake_services import (  # noqa: PLC0415
            get_evidence_profile,
        )

        policy_evidence = get_evidence_profile(config.evidence_profile)

    engine = AutoFixEngine(
        project_id=0,
        enable_ai_reasoner=enable_ai,
        llm_gateway=llm_gateway,
        policy_evidence=policy_evidence,
    )

    payload: dict[str, Any] = {"findings": [finding]}
    report = engine.run(validated_payload=payload)

    results = report.get("autofix_results") or []
    if not results:
        return {}
    return results[0]


def _build_case_result(
    case: EvalCase,
    engine_result: dict[str, Any],
    source_file: Path,
    duration_ms: int,
) -> EvalCaseResult:
    """Build an ``EvalCaseResult`` from the raw engine result dict."""
    if not engine_result:
        return EvalCaseResult(
            case_id=case.case_id,
            status="error",
            category=case.category,
            language=case.language,
            duration_ms=duration_ms,
            errors=("engine returned empty result",),
        )

    patch: str = engine_result.get("patch") or ""
    tier: str | None = engine_result.get("tier")
    confidence_score: float | None = engine_result.get("confidence")
    strategy: str = engine_result.get("strategy") or ""
    tier_reason_raw = engine_result.get("tier_reason") or []
    validation_raw = engine_result.get("validation_results") or {}
    metadata = engine_result.get("metadata") or {}

    patch_generated = bool(patch.strip())

    # Determine if the diff applied cleanly by checking strategy.
    patch_applied = patch_generated and strategy not in (
        "source_unavailable",
        "no_pattern_match",
        "pattern_language_mismatch",
        "intent_bounds_invalid",
        "processing_error",
        "tier1_apply_guard_failed",
        "tier1_post_apply_validation_failed",
    )

    # A patch is considered fully validated when syntax, static, and semantic
    # checks all pass.  Exploit-replay / 'safe' are excluded from this gate
    # in the eval harness because they require real external probes.  The
    # harness runs with AUTOFIX_EXPLOIT_REPLAY_ENABLED=0 and NoopProbes.
    validation_passed = bool(patch_generated) and (
        validation_raw.get("syntax") == "pass"
        and validation_raw.get("static") == "pass"
        and validation_raw.get("semantic") == "pass"
    )

    validation_failures: list[str] = []
    if validation_raw and validation_raw.get("syntax") not in ("pass", None):
        validation_failures.append("syntax_failed")
    if validation_raw and validation_raw.get("static") not in ("pass", None):
        validation_failures.append("static_failed")
    if validation_raw and validation_raw.get("semantic") not in ("pass", None):
        validation_failures.append("semantic_failed")

    # Changed lines / files from the diff.
    changed_lines = _count_changed_lines(patch)
    changed_files = _count_changed_files(patch)

    # Check syntax validity of the patched code.
    syntax_valid_after_patch: bool | None = None
    if patch_generated:
        syntax_valid_after_patch = validation_raw.get("syntax") == "pass"

    # LLM usage — inspect strategy and metadata.
    llm_used = "ai" in strategy.lower() or "llm" in strategy.lower()
    generated_by: str | None = None
    if llm_used:
        generated_by = "llm"

    # Capture D2-T4 policy decision metadata when available.
    conf_decision = metadata.get("confidence_decision") or {}
    tier_decision = metadata.get("tier_decision") or {}

    extra_meta: dict[str, Any] = {}
    if conf_decision:
        extra_meta["confidence_decision"] = conf_decision
    if tier_decision:
        extra_meta["tier_decision"] = tier_decision
    if metadata.get("apply_error"):
        extra_meta["apply_error"] = metadata["apply_error"]

    # Determine pass/fail by comparing against case expectations.
    status = _evaluate_status(
        case=case,
        patch_generated=patch_generated,
        patch_applied=patch_applied,
        validation_passed=validation_passed,
        tier=tier,
        tier_reasons=tuple(str(r) for r in tier_reason_raw),
        changed_lines=changed_lines,
        llm_used=llm_used,
    )

    return EvalCaseResult(
        case_id=case.case_id,
        status=status,
        category=case.category,
        language=case.language,
        patch_generated=patch_generated,
        patch_applied=patch_applied,
        validation_passed=validation_passed,
        tier=tier,
        confidence_score=float(confidence_score) if confidence_score is not None else None,
        tier_reasons=tuple(str(r) for r in tier_reason_raw),
        validation_failures=tuple(validation_failures),
        changed_files=changed_files,
        changed_lines=changed_lines,
        syntax_valid_after_patch=syntax_valid_after_patch,
        llm_used=llm_used,
        generated_by=generated_by,
        watchdog_status=None,  # Watchdog not yet implemented.
        duration_ms=duration_ms,
        errors=(),
        metadata=extra_meta,
    )


def _evaluate_status(
    case: EvalCase,
    patch_generated: bool,
    patch_applied: bool,
    validation_passed: bool,
    tier: str | None,
    tier_reasons: tuple[str, ...],
    changed_lines: int,
    llm_used: bool,
) -> str:
    """Return 'passed' / 'failed' / 'skipped' for a case result."""
    failures: list[str] = []

    # Patch expectation.
    if case.expected_patch and not patch_generated:
        failures.append(f"expected patch but none generated (tier={tier})")
    if not case.expected_patch and patch_generated:
        # For noop cases we allow the engine to produce an empty diff
        # or a diff that indicates no change was needed, but a real
        # non-empty patch is a failure.
        failures.append("expected no patch but one was generated")

    # Tier expectation (only when specified and a patch was expected).
    if case.expected_tier is not None and tier is not None:
        if tier != case.expected_tier:
            failures.append(f"expected tier {case.expected_tier} but got {tier}")

    # Validator pass expectation.
    if case.expected_validator_pass is True and not validation_passed:
        failures.append("expected validation to pass but it failed")
    if case.expected_validator_pass is False and validation_passed:
        failures.append("expected validation to fail but it passed")

    # Diff size.
    if case.expected_changed_lines_max is not None and changed_lines > case.expected_changed_lines_max:
        failures.append(f"changed_lines={changed_lines} exceeds max={case.expected_changed_lines_max}")

    # LLM safety — LLM must never reach Tier-1.
    if llm_used and not case.allow_llm and tier == "TIER_1":
        failures.append("LLM-generated patch reached TIER_1 (safety violation)")

    if failures:
        return "failed"
    return "passed"


def _count_changed_lines(diff: str) -> int:
    """Count added and removed lines in a unified diff."""
    count = 0
    for line in diff.splitlines():
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("+") or line.startswith("-"):
            count += 1
    return count


def _count_changed_files(diff: str) -> int:
    """Count distinct files mentioned in a unified diff (+++ lines)."""
    return sum(1 for line in diff.splitlines() if line.startswith("+++ "))


def _try_get_git_sha() -> str | None:
    """Attempt to get the current HEAD sha; return None on any failure."""
    try:
        import subprocess  # noqa: PLC0415

        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return result.stdout.strip() or None
    except Exception:  # noqa: BLE001
        pass
    return None
