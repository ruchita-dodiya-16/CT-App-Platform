"""Comprehensive tests for D1-T2 AutoFix orchestration – complements test_orchestration.py."""

from __future__ import annotations

import json
import time
from dataclasses import FrozenInstanceError
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults
from project_analysis.Auto.orchestration.budget import BudgetManager
from project_analysis.Auto.orchestration.cancellation import CancellationToken, CancelledError
from project_analysis.Auto.orchestration.config import OrchestrationConfigError, OrchestrationPolicy
from project_analysis.Auto.orchestration.models import (
    STAGE_APPLY,
    STAGE_CLASSIFY,
    STAGE_ORDER,
    STAGE_PATCH,
    STAGE_TIER,
    STAGE_VALIDATE,
    STAGE_WATCHDOG,
    BudgetDecision,
    OrchestratedResult,
    StageResult,
    StageStatus,
)
from project_analysis.Auto.orchestration.orchestrator import AutoFixOrchestrator
from project_analysis.Auto.orchestration.stage_recorder import StageRecorder

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _dummy_autofix_result(**overrides) -> AutoFixResult:
    defaults = dict(
        finding_id="f-1",
        pattern_id="p-1",
        tier=Tier.TIER_1,
        patch="--- a\n+++ b\n",
        confidence=0.95,
        validation_results=ValidationResults(syntax="pass", static="pass", semantic="pass", safe=True),
        strategy="deterministic",
        metadata={},
        tier_reason=("unit_test",),
    )
    defaults.update(overrides)
    return AutoFixResult(**defaults)


def _default_policy(**overrides) -> OrchestrationPolicy:
    defaults = dict(
        max_concurrent_findings=4,
        max_prs_per_minute=10,
        max_llm_cost_usd=0.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    defaults.update(overrides)
    return OrchestrationPolicy(**defaults)


# ===================================================================
# 1  StageResult model tests
# ===================================================================


class TestStageResult:
    def test_default_field_values(self):
        sr = StageResult(stage_name="classify", status=StageStatus.PENDING)
        assert sr.started_at == ""
        assert sr.ended_at == ""
        assert sr.duration_ms == 0.0
        assert sr.error == ""
        assert sr.warnings == []
        assert sr.metadata == {}

    def test_to_dict_json_serializable(self):
        sr = StageResult(
            stage_name="patch",
            status=StageStatus.SUCCEEDED,
            started_at="2026-01-01T00:00:00Z",
            ended_at="2026-01-01T00:00:01Z",
            duration_ms=1000.0,
            warnings=["lint warning"],
            metadata={"key": "value"},
        )
        d = sr.to_dict()
        roundtripped = json.loads(json.dumps(d))
        assert roundtripped == d

    def test_to_dict_status_is_string_value(self):
        sr = StageResult(stage_name="tier", status=StageStatus.FAILED, error="boom")
        d = sr.to_dict()
        assert d["status"] == "failed"
        assert d["error"] == "boom"

    def test_all_stage_status_enum_values(self):
        expected = {"pending", "running", "succeeded", "failed", "skipped", "cancelled"}
        actual = {s.value for s in StageStatus}
        assert actual == expected

    def test_stage_name_constants_and_order(self):
        assert STAGE_CLASSIFY == "classify"
        assert STAGE_PATCH == "patch"
        assert STAGE_VALIDATE == "validate"
        assert STAGE_TIER == "tier"
        assert STAGE_APPLY == "apply"
        assert STAGE_WATCHDOG == "watchdog"
        assert STAGE_ORDER == ("classify", "patch", "validate", "tier", "apply", "watchdog")


# ===================================================================
# 2  StageRecorder tests
# ===================================================================


class TestStageRecorder:
    def test_start_stage_records_running_state(self):
        rec = StageRecorder()
        rec.start_stage("classify")
        assert rec._active_name == "classify"
        assert rec._active_started_wall != ""

    def test_finish_stage_succeeded_computes_positive_duration(self):
        rec = StageRecorder()
        rec.start_stage("patch")
        time.sleep(0.005)
        rec.finish_stage("patch", StageStatus.SUCCEEDED)
        results = rec.get_results()
        assert len(results) == 1
        assert results[0].status == StageStatus.SUCCEEDED
        assert results[0].duration_ms > 0

    def test_finish_stage_failed_records_error(self):
        rec = StageRecorder()
        rec.start_stage("validate")
        rec.finish_stage("validate", StageStatus.FAILED, error="syntax error")
        results = rec.get_results()
        assert results[0].error == "syntax error"
        assert results[0].status == StageStatus.FAILED

    def test_skip_stage_records_skipped_with_reason(self):
        rec = StageRecorder()
        rec.skip_stage("watchdog", "not_configured")
        results = rec.get_results()
        assert len(results) == 1
        assert results[0].status == StageStatus.SKIPPED
        assert results[0].metadata["reason"] == "not_configured"

    def test_mark_remaining_cancelled_marks_stages_after(self):
        rec = StageRecorder()
        rec.start_stage("classify")
        rec.finish_stage("classify", StageStatus.SUCCEEDED)
        rec.mark_remaining_cancelled("classify", "user_abort")
        results = rec.get_results()
        cancelled = [r for r in results if r.status == StageStatus.CANCELLED]
        cancelled_names = {r.stage_name for r in cancelled}
        assert cancelled_names == {"patch", "validate", "tier", "apply", "watchdog"}
        for c in cancelled:
            assert c.metadata["reason"] == "user_abort"

    def test_get_results_returns_list_of_stage_results(self):
        rec = StageRecorder()
        rec.start_stage("classify")
        rec.finish_stage("classify", StageStatus.SUCCEEDED)
        rec.skip_stage("patch", "dry_run")
        results = rec.get_results()
        assert isinstance(results, list)
        assert all(isinstance(r, StageResult) for r in results)
        assert len(results) == 2

    def test_duplicate_stage_name_does_not_crash(self):
        rec = StageRecorder()
        rec.start_stage("classify")
        rec.finish_stage("classify", StageStatus.SUCCEEDED)
        rec.start_stage("classify")
        rec.finish_stage("classify", StageStatus.FAILED, error="retry")
        results = rec.get_results()
        assert len(results) == 2
        assert results[0].status == StageStatus.SUCCEEDED
        assert results[1].status == StageStatus.FAILED

    def test_disabled_recorder_is_noop(self):
        rec = StageRecorder(enabled=False)
        rec.start_stage("classify")
        rec.finish_stage("classify", StageStatus.SUCCEEDED)
        rec.skip_stage("patch", "nope")
        rec.mark_remaining_cancelled("classify", "cancel")
        assert rec.get_results() == []


# ===================================================================
# 3  OrchestrationPolicy tests
# ===================================================================


class TestOrchestrationPolicy:
    def test_from_env_all_defaults(self, monkeypatch: pytest.MonkeyPatch):
        for var in (
            "AUTOFIX_MAX_CONCURRENT",
            "AUTOFIX_MAX_PRS_PER_MINUTE",
            "AUTOFIX_MAX_LLM_COST_USD",
            "AUTOFIX_ENABLE_EVIDENCE",
            "AUTOFIX_ENABLE_WATCHDOG",
            "AUTOFIX_FAIL_FAST",
        ):
            monkeypatch.delenv(var, raising=False)

        policy = OrchestrationPolicy.from_env()
        assert policy.max_concurrent_findings == 4
        assert policy.max_prs_per_minute == 10
        assert policy.max_llm_cost_usd == 0.0
        assert policy.enable_context_evidence is False
        assert policy.enable_watchdog is False
        assert policy.fail_fast is False

    def test_from_env_custom_values(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AUTOFIX_MAX_CONCURRENT", "8")
        monkeypatch.setenv("AUTOFIX_MAX_PRS_PER_MINUTE", "5")
        monkeypatch.setenv("AUTOFIX_MAX_LLM_COST_USD", "25.50")
        monkeypatch.setenv("AUTOFIX_ENABLE_EVIDENCE", "true")
        monkeypatch.setenv("AUTOFIX_ENABLE_WATCHDOG", "1")
        monkeypatch.setenv("AUTOFIX_FAIL_FAST", "yes")

        policy = OrchestrationPolicy.from_env()
        assert policy.max_concurrent_findings == 8
        assert policy.max_prs_per_minute == 5
        assert policy.max_llm_cost_usd == 25.50
        assert policy.enable_context_evidence is True
        assert policy.enable_watchdog is True
        assert policy.fail_fast is True

    def test_negative_max_concurrent_raises(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AUTOFIX_MAX_CONCURRENT", "-1")
        with pytest.raises(OrchestrationConfigError, match="non-negative"):
            OrchestrationPolicy.from_env()

    def test_policy_is_frozen(self):
        policy = _default_policy()
        with pytest.raises(FrozenInstanceError):
            policy.max_concurrent_findings = 99  # type: ignore[misc]

    def test_policy_fields_correct_types(self):
        policy = _default_policy(
            max_concurrent_findings=2,
            max_prs_per_minute=5,
            max_llm_cost_usd=10.0,
            enable_context_evidence=True,
            enable_watchdog=True,
            fail_fast=True,
        )
        assert isinstance(policy.max_concurrent_findings, int)
        assert isinstance(policy.max_prs_per_minute, int)
        assert isinstance(policy.max_llm_cost_usd, float)
        assert isinstance(policy.enable_context_evidence, bool)
        assert isinstance(policy.enable_watchdog, bool)
        assert isinstance(policy.fail_fast, bool)


# ===================================================================
# 4  BudgetManager tests
# ===================================================================


class TestBudgetManager:
    def test_pr_budget_at_exact_limit(self):
        policy = _default_policy(max_prs_per_minute=2)
        bm = BudgetManager(policy)
        bm.record_pr_created_sync()
        bm.record_pr_created_sync()
        decision = bm.check_pr_budget_sync()
        assert decision.allowed is False
        assert decision.remaining == 0

    def test_record_pr_created_increments_count(self):
        policy = _default_policy(max_prs_per_minute=5)
        bm = BudgetManager(policy)
        d1 = bm.check_pr_budget_sync()
        assert d1.remaining == 5
        bm.record_pr_created_sync()
        d2 = bm.check_pr_budget_sync()
        assert d2.remaining == 4

    def test_llm_cost_tracking(self):
        policy = _default_policy(max_llm_cost_usd=10.0)
        bm = BudgetManager(policy)
        assert bm.check_llm_budget_sync().allowed is True
        bm.record_llm_cost_sync(7.0)
        assert bm.check_llm_budget_sync().allowed is True
        assert bm.check_llm_budget_sync().remaining == pytest.approx(3.0)
        bm.record_llm_cost_sync(4.0)
        decision = bm.check_llm_budget_sync()
        assert decision.allowed is False
        assert decision.remaining == 0.0

    def test_budget_decision_to_dict_serializable(self):
        bd = BudgetDecision(
            budget_type="pr_per_minute",
            allowed=True,
            remaining=5,
            reason="",
        )
        d = bd.to_dict()
        roundtripped = json.loads(json.dumps(d))
        assert roundtripped == d
        assert d["budget_type"] == "pr_per_minute"
        assert d["allowed"] is True


# ===================================================================
# 5  CancellationToken tests
# ===================================================================


class TestCancellationToken:
    def test_not_cancelled_by_default(self):
        token = CancellationToken()
        assert token.cancelled is False
        token.check_cancelled()  # should not raise

    def test_cancel_sets_cancelled(self):
        token = CancellationToken()
        token.cancel()
        assert token.cancelled is True

    def test_check_cancelled_raises_after_cancel(self):
        token = CancellationToken()
        token.cancel()
        with pytest.raises(CancelledError, match="cancelled"):
            token.check_cancelled()


# ===================================================================
# 6  Pipeline compat / integration tests
# ===================================================================


class TestPipelineCompat:
    def test_legacy_dict_finding_through_orchestrator(self):
        stub = _dummy_autofix_result(finding_id="legacy-1")
        engine = MagicMock()
        engine.project_id = 100
        engine._process_finding_staged = MagicMock(return_value=(stub, []))

        policy = _default_policy()
        orch = AutoFixOrchestrator(engine, policy=policy)
        payload = {"findings": [{"id": "legacy-1", "locations": []}]}
        report = orch.run_sync(payload)

        assert len(report["autofix_results"]) == 1
        engine._process_finding_staged.assert_called_once()
        row = report["autofix_results"][0]
        assert row["finding_id"] == "legacy-1"

    def test_autofix_result_backward_compatible_fields(self):
        result = _dummy_autofix_result()
        required_fields = (
            "finding_id",
            "pattern_id",
            "tier",
            "patch",
            "confidence",
            "validation_results",
            "strategy",
            "metadata",
            "tier_reason",
        )
        d = result.to_dict()
        for field_name in required_fields:
            assert field_name in d, f"Missing backward-compat field: {field_name}"

    def test_orchestrated_result_wraps_inner_correctly(self):
        inner = _dummy_autofix_result(finding_id="wrap-1", patch="fix_patch")
        orch_result = OrchestratedResult(
            finding_id="wrap-1",
            autofix_result=inner,
            stages=[
                StageResult(stage_name="classify", status=StageStatus.SUCCEEDED),
            ],
        )
        d = orch_result.to_dict()
        assert d["finding_id"] == "wrap-1"
        assert d["patch"] == "fix_patch"
        assert d["metadata"]["orchestration"]["finding_id"] == "wrap-1"
        assert len(d["metadata"]["orchestration"]["stages"]) == 1

    def test_watchdog_metadata_in_orchestrated_result(self):
        inner = _dummy_autofix_result()
        orch_result = OrchestratedResult(
            finding_id="wd-1",
            autofix_result=inner,
            watchdog_window_id="win-abc",
            watchdog_status="monitoring",
        )
        d = orch_result.to_dict()
        orch_meta = d["metadata"]["orchestration"]
        assert "watchdog_window_id" in orch_meta
        assert orch_meta["watchdog_window_id"] == "win-abc"
        assert orch_meta["watchdog_status"] == "monitoring"

    def test_orchestrated_result_full_to_dict_is_json_serializable(self):
        from project_analysis.Auto.orchestration.models import EvidenceSummary

        inner = _dummy_autofix_result()
        orch_result = OrchestratedResult(
            finding_id="ser-1",
            autofix_result=inner,
            stages=[
                StageResult(stage_name="classify", status=StageStatus.SUCCEEDED),
                StageResult(stage_name="patch", status=StageStatus.FAILED, error="e"),
            ],
            evidence=EvidenceSummary(owners=["team-a"], is_hot_path=True),
            watchdog_window_id="w-1",
            watchdog_status="passed",
        )
        d = orch_result.to_dict()
        roundtripped = json.loads(json.dumps(d))
        assert roundtripped == d
