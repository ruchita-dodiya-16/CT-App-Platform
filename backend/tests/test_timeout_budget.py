"""
Tests for the Stage Budget system (Phase 1: unified timeout contract).

Verifies:
  - StageBudget derives correct timeout ratios
  - Proxy timeout always exceeds alias timeout
  - get_stage_budget returns correct budget per stage
  - all_budgets covers all stages
  - env-var override of total_seconds works
  - assert_alias_timeouts_within_proxy_budget raises on violation
"""

from __future__ import annotations

import os

import pytest

from ai_runtime.budgets import (
    StageBudget,
    all_budgets,
    assert_alias_timeouts_within_proxy_budget,
    get_stage_budget,
)


class TestStageBudget:
    def test_ratios_sum_within_budget(self):
        budget = StageBudget("test", 600.0)
        assert budget.alias_timeout_seconds + budget.retry_budget_seconds <= budget.total_seconds

    def test_proxy_timeout_exceeds_alias(self):
        for stage in ("runtime_config", "architecture", "threat_modeler", "verification"):
            budget = get_stage_budget(stage)
            assert budget.proxy_timeout_seconds > budget.alias_timeout_seconds, (
                f"{stage}: proxy_timeout ({budget.proxy_timeout_seconds:.0f}s) must exceed "
                f"alias_timeout ({budget.alias_timeout_seconds:.0f}s)"
            )

    def test_proxy_has_30s_flat_buffer(self):
        budget = StageBudget("any", 200.0)
        assert budget.proxy_timeout_seconds == budget.alias_timeout_seconds + 30.0

    def test_alias_timeout_is_40_pct(self):
        budget = StageBudget("any", 100.0)
        assert budget.alias_timeout_seconds == pytest.approx(40.0)

    def test_per_call_timeout_is_30_pct(self):
        budget = StageBudget("any", 100.0)
        assert budget.per_call_timeout_seconds == pytest.approx(30.0)

    def test_retry_budget_is_30_pct(self):
        budget = StageBudget("any", 100.0)
        assert budget.retry_budget_seconds == pytest.approx(30.0)

    def test_frozen_dataclass(self):
        budget = StageBudget("test", 300.0)
        with pytest.raises((AttributeError, TypeError)):
            budget.total_seconds = 999.0  # type: ignore[misc]


class TestGetStageBudget:
    def test_known_stages_return_budget(self):
        for stage in ("runtime_config", "architecture", "threat_modeler", "verification"):
            budget = get_stage_budget(stage)
            assert budget.stage_name == stage
            assert budget.total_seconds > 0

    def test_unknown_stage_returns_default(self):
        budget = get_stage_budget("totally_unknown_stage")
        assert budget.stage_name == "default"

    def test_fast_mode_shorter_than_full_mode(self):
        fast = get_stage_budget("architecture", fast_mode=True)
        full = get_stage_budget("architecture", fast_mode=False)
        assert fast.total_seconds < full.total_seconds

    def test_env_var_override(self, monkeypatch):
        monkeypatch.setenv("STAGE_BUDGET_ARCHITECTURE_SECONDS", "42")
        budget = get_stage_budget("architecture")
        assert budget.total_seconds == pytest.approx(42.0)

    def test_env_var_negative_ignored(self, monkeypatch):
        """Negative override is ignored; default is returned."""
        monkeypatch.setenv("STAGE_BUDGET_ARCHITECTURE_SECONDS", "-10")
        budget = get_stage_budget("architecture")
        assert budget.total_seconds > 0
        assert budget.total_seconds != -10.0


class TestAllBudgets:
    def test_returns_all_stages(self):
        budgets = all_budgets()
        expected = {"runtime_config", "architecture", "threat_modeler", "verification", "sub_agent", "default"}
        assert set(budgets.keys()) == expected

    def test_all_proxy_timeouts_exceed_alias(self):
        for name, budget in all_budgets().items():
            assert budget.proxy_timeout_seconds > budget.alias_timeout_seconds, f"{name}: proxy must exceed alias"


class TestAssertAliasTimeoutsWithinProxyBudget:
    def test_within_budget_does_not_raise(self):
        budget = get_stage_budget("architecture")
        # Any timeout within proxy budget should not raise
        assert_alias_timeouts_within_proxy_budget(
            "architecture",
            alias_timeout_seconds=budget.alias_timeout_seconds - 1,
        )

    def test_exceeds_budget_raises(self):
        budget = get_stage_budget("runtime_config")
        with pytest.raises(AssertionError, match="proxy timeout"):
            assert_alias_timeouts_within_proxy_budget(
                "runtime_config",
                alias_timeout_seconds=budget.proxy_timeout_seconds + 1.0,
            )
