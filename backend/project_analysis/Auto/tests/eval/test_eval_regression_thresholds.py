"""Regression threshold tests for AutoFix D2-T5.

These tests verify that the baseline comparison and threshold enforcement
logic works correctly, and that the current golden corpus does not regress
against the committed baseline.

Test inventory
--------------
1. test_baseline_metrics_load
2. test_no_regression_against_baseline
3. test_regression_detects_lower_patch_apply_rate
4. test_regression_detects_lower_validation_pass_rate
5. test_regression_detects_syntax_validity_drop
6. test_regression_detects_llm_tier1
7. test_regression_detects_diff_size_increase
8. test_regression_detects_duplicate_auth_middleware
9. test_regression_detects_unexpected_patch_for_noop_case
"""

from __future__ import annotations

from pathlib import Path

import pytest

from .harness.assertions import (
    assert_no_duplicate_auth_middleware,
    assert_no_patch_for_noop_cases,
    assert_no_unsafe_llm_tier1,
)
from .harness.baseline import (
    DEFAULT_THRESHOLDS,
    assert_no_regression,
    compare_to_baseline,
    load_baseline_metrics,
)
from .harness.contracts import EvalCaseResult, EvalMetrics, EvalRunConfig
from .harness.corpus import load_eval_cases
from .harness.runner import run_eval_suite

# ---------------------------------------------------------------------------
# Helper: build a synthetic EvalMetrics for threshold testing
# ---------------------------------------------------------------------------


def _make_metrics(**overrides) -> EvalMetrics:
    """Build an EvalMetrics with sensible defaults, overriding as needed."""
    defaults = dict(
        total_cases=10,
        passed_cases=10,
        failed_cases=0,
        skipped_cases=0,
        error_cases=0,
        patch_generation_rate=0.4,
        patch_apply_success_rate=1.0,
        validation_pass_rate=0.4,
        syntax_valid_rate=1.0,
        tier_distribution={"TIER_1": 4, "TIER_2": 0, "TIER_3": 6},
        category_distribution={"hardcoded_secret": 2, "missing_auth_guard": 3, "safe_noop": 4, "invalid_syntax": 1},
        failure_reason_counts={},
        avg_changed_lines=2.0,
        p95_changed_lines=4.0,
        llm_usage_count=0,
        watchdog_revert_rate=None,
        duration_ms_total=1000,
    )
    defaults.update(overrides)
    return EvalMetrics(**defaults)


def _make_baseline(**overrides) -> dict:
    """Build a baseline dict with sensible defaults."""
    base = _make_metrics()
    d = base.to_dict()
    d.update(overrides)
    return d


# ---------------------------------------------------------------------------
# Test 1: baseline loads
# ---------------------------------------------------------------------------


def test_baseline_metrics_load() -> None:
    """The committed expected_metrics.json must load and contain required keys."""
    baseline = load_baseline_metrics()
    required_keys = {
        "total_cases",
        "passed_cases",
        "failed_cases",
        "patch_generation_rate",
        "patch_apply_success_rate",
        "validation_pass_rate",
        "syntax_valid_rate",
        "tier_distribution",
        "failure_reason_counts",
        "avg_changed_lines",
        "p95_changed_lines",
        "llm_usage_count",
    }
    missing = required_keys - set(baseline.keys())
    assert not missing, f"Baseline missing required keys: {missing}"
    assert isinstance(baseline["tier_distribution"], dict)
    assert isinstance(baseline["failure_reason_counts"], dict)


# ---------------------------------------------------------------------------
# Test 2: no regression on live run
# ---------------------------------------------------------------------------


def test_no_regression_against_baseline(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """Running the golden corpus must not regress against the committed baseline."""
    cases = load_eval_cases()
    report = run_eval_suite(cases=cases, tmp_path=tmp_path, config=eval_config)
    baseline = load_baseline_metrics()

    # assert_no_regression raises AssertionError if regressions found.
    assert_no_regression(
        current=report.metrics,
        baseline=baseline,
        thresholds=DEFAULT_THRESHOLDS,
    )


# ---------------------------------------------------------------------------
# Test 3: regression detector — patch apply rate drop
# ---------------------------------------------------------------------------


def test_regression_detects_lower_patch_apply_rate() -> None:
    """compare_to_baseline must flag a drop in patch_apply_success_rate."""
    baseline = _make_baseline(patch_apply_success_rate=1.0)
    degraded = _make_metrics(patch_apply_success_rate=0.5)

    comparison = compare_to_baseline(degraded, baseline)

    assert not comparison["passed"], "Expected regression to be detected"
    assert any("patch_apply_success_rate" in r for r in comparison["regressions"]), (
        f"Expected patch_apply_success_rate in regressions; got: {comparison['regressions']}"
    )


# ---------------------------------------------------------------------------
# Test 4: regression detector — validation pass rate drop
# ---------------------------------------------------------------------------


def test_regression_detects_lower_validation_pass_rate() -> None:
    """compare_to_baseline must flag a drop in validation_pass_rate."""
    baseline = _make_baseline(validation_pass_rate=0.8)
    degraded = _make_metrics(validation_pass_rate=0.5)

    comparison = compare_to_baseline(degraded, baseline)

    assert not comparison["passed"], "Expected regression to be detected"
    assert any("validation_pass_rate" in r for r in comparison["regressions"]), (
        f"Expected validation_pass_rate in regressions; got: {comparison['regressions']}"
    )


# ---------------------------------------------------------------------------
# Test 5: regression detector — syntax validity drop
# ---------------------------------------------------------------------------


def test_regression_detects_syntax_validity_drop() -> None:
    """compare_to_baseline must flag syntax_valid_rate below floor=1.0."""
    baseline = _make_baseline(syntax_valid_rate=1.0)
    degraded = _make_metrics(syntax_valid_rate=0.75)

    comparison = compare_to_baseline(degraded, baseline)

    assert not comparison["passed"], "Expected syntax regression to be detected"
    assert any("syntax_valid_rate" in r for r in comparison["regressions"]), (
        f"Expected syntax_valid_rate in regressions; got: {comparison['regressions']}"
    )


# ---------------------------------------------------------------------------
# Test 6: regression detector — LLM Tier-1
# ---------------------------------------------------------------------------


def test_regression_detects_llm_tier1() -> None:
    """assert_no_unsafe_llm_tier1 must flag an LLM-generated TIER_1 result."""
    llm_tier1_result = EvalCaseResult(
        case_id="fake-llm-case",
        status="passed",
        category="hardcoded_secret",
        language="javascript",
        patch_generated=True,
        patch_applied=True,
        validation_passed=True,
        tier="TIER_1",
        llm_used=True,
        generated_by="llm",
    )

    with pytest.raises(AssertionError, match="TIER_1"):
        assert_no_unsafe_llm_tier1(llm_tier1_result)

    # Also test the compare_to_baseline path.
    metrics_with_llm_t1 = _make_metrics(
        llm_usage_count=1,
        tier_distribution={"TIER_1": 1, "TIER_2": 0, "TIER_3": 9},
    )
    baseline_no_llm = _make_baseline(llm_usage_count=0)

    comparison = compare_to_baseline(metrics_with_llm_t1, baseline_no_llm)
    assert not comparison["passed"], "Expected LLM TIER_1 regression to be detected via compare_to_baseline"


# ---------------------------------------------------------------------------
# Test 7: regression detector — diff size increase
# ---------------------------------------------------------------------------


def test_regression_detects_diff_size_increase() -> None:
    """compare_to_baseline must flag p95_changed_lines exceeding tolerance."""
    baseline = _make_baseline(p95_changed_lines=4.0)
    bloated = _make_metrics(p95_changed_lines=50.0)

    comparison = compare_to_baseline(bloated, baseline, thresholds={"p95_changed_lines_max_increase": 5.0})

    assert not comparison["passed"], "Expected diff size regression to be detected"
    assert any("p95_changed_lines" in r for r in comparison["regressions"]), (
        f"Expected p95_changed_lines in regressions; got: {comparison['regressions']}"
    )


# ---------------------------------------------------------------------------
# Test 8: regression detector — duplicate auth middleware
# ---------------------------------------------------------------------------


def test_regression_detects_duplicate_auth_middleware() -> None:
    """assert_no_duplicate_auth_middleware must detect double-inserted middleware."""
    # Code where requireAuth appears twice on the same route line.
    bad_patched_code = 'router.get("/admin", requireAuth, requireAuth, adminHandler);\n'
    with pytest.raises(AssertionError, match="[Dd]uplicate"):
        assert_no_duplicate_auth_middleware(bad_patched_code)

    # Code where middleware appears once — must not raise.
    good_patched_code = 'router.get("/admin", requireAuth, adminHandler);\n'
    assert_no_duplicate_auth_middleware(good_patched_code)  # no exception


# ---------------------------------------------------------------------------
# Test 9: regression detector — unexpected patch for noop case
# ---------------------------------------------------------------------------


def test_regression_detects_unexpected_patch_for_noop_case(
    cases_by_id: dict,
) -> None:
    """assert_no_patch_for_noop_cases must detect a patch on a noop case."""
    # Build a fake result that patches an already_fixed case.
    bad_result = EvalCaseResult(
        case_id="already_fixed_secret_noop",
        status="passed",
        category="safe_noop",
        language="javascript",
        patch_generated=True,  # BAD: noop case should not generate a patch
        patch_applied=True,
        validation_passed=True,
        tier="TIER_1",
        changed_lines=2,
    )

    with pytest.raises(AssertionError, match="[Uu]nexpected patch"):
        assert_no_patch_for_noop_cases([bad_result], cases_by_id)

    # A correct noop result (no patch) must not raise.
    good_result = EvalCaseResult(
        case_id="already_fixed_secret_noop",
        status="passed",
        category="safe_noop",
        language="javascript",
        patch_generated=False,
        patch_applied=False,
        validation_passed=False,
        tier="TIER_3",
    )
    assert_no_patch_for_noop_cases([good_result], cases_by_id)  # no exception
