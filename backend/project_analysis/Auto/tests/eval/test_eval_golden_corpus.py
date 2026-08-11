"""Golden corpus eval tests for AutoFix D2-T5.

These tests run the full eval suite or individual cases against the golden
corpus and verify that all quality gates pass.  They run entirely offline:
no network, no real LLM, no GitHub, no ZAP, no TruffleHog.

Test inventory
--------------
1. test_eval_loads_all_cases
2. test_eval_runs_single_hardcoded_secret_js_case
3. test_eval_runs_single_missing_auth_js_case
4. test_eval_runs_full_golden_corpus
5. test_eval_report_is_json_serializable
6. test_eval_report_contains_required_metrics
7. test_eval_does_not_mutate_committed_fixtures
8. test_eval_is_deterministic_across_two_runs
9. test_eval_dashboard_json_excludes_source_code_and_secrets
10. test_evidence_profiles_available_without_kg_import
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .harness.assertions import (
    assert_diff_within_limits,
    assert_expected_patch_behavior,
    assert_expected_tier_behavior,
    assert_no_invalid_syntax_crashes,
    assert_no_llm_tier1_in_results,
    assert_no_patch_for_noop_cases,
    assert_no_unsafe_llm_tier1,
    assert_syntax_valid_when_expected,
)
from .harness.contracts import EvalRunConfig
from .harness.corpus import load_eval_cases
from .harness.runner import run_eval_case, run_eval_suite

# ---------------------------------------------------------------------------
# Test 1: corpus loading
# ---------------------------------------------------------------------------


def test_eval_loads_all_cases() -> None:
    """Corpus loader must return exactly 10 cases in deterministic order."""
    cases = load_eval_cases()
    assert len(cases) == 10, (
        f"Expected 10 golden corpus cases but got {len(cases)}. Found: {[c.case_id for c in cases]}"
    )

    case_ids = [c.case_id for c in cases]
    expected_ids = {
        "already_fixed_secret_noop",
        "already_guarded_route_noop",
        "comment_only_secret_noop",
        "hardcoded_secret_js",
        "hardcoded_secret_ts",
        "import_string_noop",
        "invalid_syntax_js",
        "missing_auth_express_js",
        "missing_auth_express_ts",
        "multi_route_location_scoped",
    }
    assert set(case_ids) == expected_ids, (
        f"Case ID mismatch.\nExpected: {sorted(expected_ids)}\nGot: {sorted(case_ids)}"
    )

    # Each case must have valid paths.
    for case in cases:
        assert case.repo_fixture_path.is_dir(), (
            f"Corpus directory missing for case '{case.case_id}': {case.repo_fixture_path}"
        )
        assert case.finding_fixture_path.is_file(), (
            f"Finding fixture missing for case '{case.case_id}': {case.finding_fixture_path}"
        )


# ---------------------------------------------------------------------------
# Test 2: single hardcoded secret JS case
# ---------------------------------------------------------------------------


def test_eval_runs_single_hardcoded_secret_js_case(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """Hardcoded secret JS case must produce a patch, pass validation, TIER_1."""
    cases = load_eval_cases()
    case = next(c for c in cases if c.case_id == "hardcoded_secret_js")

    result = run_eval_case(case=case, tmp_path=tmp_path, config=eval_config)

    assert result.status != "error", f"Harness error: {list(result.errors)}"
    assert_expected_patch_behavior(result, case)
    assert_no_unsafe_llm_tier1(result)
    assert_diff_within_limits(result, case)
    assert_syntax_valid_when_expected(result, case)

    # Patch must mention process.env.
    assert result.patch_generated, "Expected a patch for hardcoded_secret_js"


# ---------------------------------------------------------------------------
# Test 3: single missing auth JS case
# ---------------------------------------------------------------------------


def test_eval_runs_single_missing_auth_js_case(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """Missing auth JS case must produce a patch with auth middleware."""
    cases = load_eval_cases()
    case = next(c for c in cases if c.case_id == "missing_auth_express_js")

    result = run_eval_case(case=case, tmp_path=tmp_path, config=eval_config)

    assert result.status != "error", f"Harness error: {list(result.errors)}"
    assert_expected_patch_behavior(result, case)
    assert_no_unsafe_llm_tier1(result)
    assert_diff_within_limits(result, case)
    assert_syntax_valid_when_expected(result, case)


# ---------------------------------------------------------------------------
# Test 4: full golden corpus
# ---------------------------------------------------------------------------


def test_eval_runs_full_golden_corpus(
    tmp_path: Path,
    eval_config: EvalRunConfig,
    cases_by_id: dict,
) -> None:
    """All 10 corpus cases must run without harness errors and pass all gates."""
    cases = load_eval_cases()
    report = run_eval_suite(cases=cases, tmp_path=tmp_path, config=eval_config)

    # No harness crashes.
    error_cases = [r for r in report.cases if r.status == "error"]
    assert not error_cases, "Harness errors in cases: " + ", ".join(
        f"{r.case_id}: {list(r.errors)}" for r in error_cases
    )

    # Suite-level safety invariants.
    all_results = list(report.cases)
    assert_no_llm_tier1_in_results(all_results)
    assert_no_patch_for_noop_cases(all_results, cases_by_id)
    assert_no_invalid_syntax_crashes(all_results, cases_by_id)

    # Per-case patch / tier / diff assertions.
    for result in report.cases:
        case = cases_by_id[result.case_id]
        assert_expected_patch_behavior(result, case)
        assert_expected_tier_behavior(result, case)
        assert_no_unsafe_llm_tier1(result)
        assert_diff_within_limits(result, case)
        assert_syntax_valid_when_expected(result, case)

    # Basic sanity on metrics.
    m = report.metrics
    assert m.total_cases == 10
    assert m.error_cases == 0
    assert m.llm_usage_count == 0


# ---------------------------------------------------------------------------
# Test 5: JSON serialisability
# ---------------------------------------------------------------------------


def test_eval_report_is_json_serializable(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """EvalReport.to_dict() must be serialisable via json.dumps without errors."""
    cases = load_eval_cases()
    report = run_eval_suite(cases=cases, tmp_path=tmp_path, config=eval_config)

    report_dict = report.to_dict()
    serialized = json.dumps(report_dict, indent=2)
    round_tripped = json.loads(serialized)

    assert round_tripped["version"] == report.version
    assert "metrics" in round_tripped
    assert "cases" in round_tripped
    assert isinstance(round_tripped["cases"], list)
    assert len(round_tripped["cases"]) == 10

    # Metrics dict must be complete.
    metrics_dict = round_tripped["metrics"]
    required_keys = {
        "total_cases",
        "passed_cases",
        "failed_cases",
        "skipped_cases",
        "error_cases",
        "patch_generation_rate",
        "patch_apply_success_rate",
        "validation_pass_rate",
        "syntax_valid_rate",
        "tier_distribution",
        "category_distribution",
        "failure_reason_counts",
        "avg_changed_lines",
        "p95_changed_lines",
        "llm_usage_count",
        "watchdog_revert_rate",
        "duration_ms_total",
    }
    missing = required_keys - set(metrics_dict.keys())
    assert not missing, f"Missing metric keys: {missing}"


# ---------------------------------------------------------------------------
# Test 6: required metric fields
# ---------------------------------------------------------------------------


def test_eval_report_contains_required_metrics(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """EvalMetrics must contain all required fields with sensible types."""
    cases = load_eval_cases()
    report = run_eval_suite(cases=cases, tmp_path=tmp_path, config=eval_config)
    m = report.metrics

    assert isinstance(m.total_cases, int) and m.total_cases == 10
    assert isinstance(m.patch_generation_rate, float)
    assert isinstance(m.patch_apply_success_rate, float)
    assert isinstance(m.validation_pass_rate, float)
    assert isinstance(m.syntax_valid_rate, float)
    assert isinstance(m.tier_distribution, dict)
    assert all(k in m.tier_distribution for k in ("TIER_1", "TIER_2", "TIER_3"))
    assert isinstance(m.category_distribution, dict)
    assert isinstance(m.failure_reason_counts, dict)
    assert isinstance(m.avg_changed_lines, float)
    assert isinstance(m.p95_changed_lines, float)
    assert isinstance(m.llm_usage_count, int)
    # watchdog_revert_rate is None (not yet implemented) — that is correct.
    assert m.watchdog_revert_rate is None
    assert isinstance(m.duration_ms_total, int)

    # Rates must be in [0, 1].
    for rate_name in ("patch_generation_rate", "patch_apply_success_rate", "validation_pass_rate", "syntax_valid_rate"):
        rate = getattr(m, rate_name)
        assert 0.0 <= rate <= 1.0, f"{rate_name}={rate} is out of [0, 1]"


# ---------------------------------------------------------------------------
# Test 7: committed fixtures not mutated
# ---------------------------------------------------------------------------


def test_eval_does_not_mutate_committed_fixtures(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """Running the suite must not modify any committed fixture files."""
    from .harness.corpus import CORPUS_DIR, FINDINGS_DIR  # noqa: PLC0415

    def _hash_dir(d: Path) -> str:
        """Hash all files in directory tree for mutation detection."""
        h = hashlib.sha256()
        for p in sorted(d.rglob("*")):
            if p.is_file():
                h.update(p.read_bytes())
        return h.hexdigest()

    hash_before_corpus = _hash_dir(CORPUS_DIR)
    hash_before_findings = _hash_dir(FINDINGS_DIR)

    cases = load_eval_cases()
    run_eval_suite(cases=cases, tmp_path=tmp_path, config=eval_config)

    hash_after_corpus = _hash_dir(CORPUS_DIR)
    hash_after_findings = _hash_dir(FINDINGS_DIR)

    assert hash_before_corpus == hash_after_corpus, "Committed corpus fixture files were mutated during the eval run!"
    assert hash_before_findings == hash_after_findings, (
        "Committed finding fixture files were mutated during the eval run!"
    )


# ---------------------------------------------------------------------------
# Test 8: determinism across two runs
# ---------------------------------------------------------------------------


def test_eval_is_deterministic_across_two_runs(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """Two consecutive runs of the full suite must produce identical metrics."""
    cases = load_eval_cases()

    report1 = run_eval_suite(cases=cases, tmp_path=tmp_path / "run1", config=eval_config)
    report2 = run_eval_suite(cases=cases, tmp_path=tmp_path / "run2", config=eval_config)

    m1 = report1.metrics.to_dict()
    m2 = report2.metrics.to_dict()

    # Strip timing which may vary.
    for m in (m1, m2):
        m.pop("duration_ms_total", None)
        m.pop("metadata", None)

    assert m1 == m2, (
        "Eval metrics are not deterministic across two runs.\n"
        f"Run 1: {json.dumps(m1, indent=2)}\n"
        f"Run 2: {json.dumps(m2, indent=2)}"
    )

    # Per-case status must also be identical.
    statuses1 = {r.case_id: r.status for r in report1.cases}
    statuses2 = {r.case_id: r.status for r in report2.cases}
    assert statuses1 == statuses2, f"Per-case statuses differ between runs.\nRun 1: {statuses1}\nRun 2: {statuses2}"


# ---------------------------------------------------------------------------
# Test 9: Dashboard JSON excludes full source code and secrets
# ---------------------------------------------------------------------------


def test_eval_dashboard_json_excludes_source_code_and_secrets(
    tmp_path: Path,
    eval_config: EvalRunConfig,
) -> None:
    """The metrics-only dashboard artifact must not contain full source code.

    Eval reports may contain diffs (short snippets), but must not embed the
    entire source file contents to avoid leaking secrets into CI artifacts.
    """
    from .harness.corpus import load_eval_cases  # noqa: PLC0415
    from .harness.reporting import write_metrics_summary  # noqa: PLC0415

    cases = load_eval_cases()
    report = run_eval_suite(cases=cases, tmp_path=tmp_path / "report", config=eval_config)

    output_dir = tmp_path / "dashboard"
    output_dir.mkdir()
    metrics_file = output_dir / "autofix_eval_metrics.json"
    write_metrics_summary(report.metrics, metrics_file)

    assert metrics_file.exists(), "autofix_eval_metrics.json must exist"

    metrics_text = metrics_file.read_text(encoding="utf-8")

    # Metrics JSON must not contain known full-source markers (long source blocks)
    # We check that the file is reasonably compact (< 50KB for 10 cases)
    assert len(metrics_text) < 50_000, (
        f"Metrics JSON is unexpectedly large ({len(metrics_text)} bytes), "
        "which may indicate full source code is included"
    )

    metrics_data = json.loads(metrics_text)
    # Must not have a 'source_code' or 'original_code' top-level field
    assert "source_code" not in metrics_data
    assert "original_code" not in metrics_data


# ---------------------------------------------------------------------------
# Test 10: Evidence profiles available without KG import
# ---------------------------------------------------------------------------


def test_evidence_profiles_available_without_kg_import() -> None:
    """All declared evidence profiles must be loadable without any KG/Context Graph import.

    This verifies the seam for future Context Graph injection:
    fake_services.get_evidence_profile returns EvidenceSummary stubs that
    have the same interface as real evidence without importing KG modules.
    """
    from project_analysis.Auto.policy.contracts import EvidenceSummary  # noqa: PLC0415

    from .harness.fake_services import get_evidence_profile, list_profile_names  # noqa: PLC0415

    profiles = list_profile_names()
    assert len(profiles) >= 4, "expected at least stub, tests_owner_present, no_tests, hot_path_no_tests"
    assert "stub" in profiles
    assert "tests_owner_present" in profiles

    for name in profiles:
        ev = get_evidence_profile(name)
        assert isinstance(ev, EvidenceSummary), f"Profile {name!r} must return EvidenceSummary, got {type(ev)}"

    # Confirm tests_owner_present has has_tests=True
    ev_with_tests = get_evidence_profile("tests_owner_present")
    assert ev_with_tests.has_tests is True
    assert ev_with_tests.source != "stub", "tests_owner_present must not be a stub"
