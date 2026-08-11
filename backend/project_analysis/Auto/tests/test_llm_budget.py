"""Tests for BudgetTracker — token/cost/round enforcement."""

from __future__ import annotations

from project_analysis.Auto.llm.budget import BudgetTracker
from project_analysis.Auto.llm.contracts import LLMUsage


def _tracker(**kwargs) -> BudgetTracker:
    defaults = dict(
        max_tokens=10_000,
        max_cost_usd=1.0,
        max_candidates=3,
        max_repair_rounds=3,
    )
    defaults.update(kwargs)
    return BudgetTracker(**defaults)


# ---------------------------------------------------------------------------
# Max candidates enforced
# ---------------------------------------------------------------------------


def test_max_candidates_enforced():
    b = _tracker(max_candidates=2)
    b.record_usage(LLMUsage(total_tokens=100), is_repair=False)
    b.record_usage(LLMUsage(total_tokens=100), is_repair=False)
    ok, reason = b.can_generate()
    assert ok is False
    assert "max_candidates_reached" in reason


def test_can_generate_initially():
    b = _tracker()
    ok, _ = b.can_generate()
    assert ok is True


# ---------------------------------------------------------------------------
# Max repair rounds enforced
# ---------------------------------------------------------------------------


def test_max_repair_rounds_enforced():
    b = _tracker(max_repair_rounds=2)
    b.record_usage(LLMUsage(total_tokens=10), is_repair=True)
    b.record_usage(LLMUsage(total_tokens=10), is_repair=True)
    ok, reason = b.can_repair()
    assert ok is False
    assert "max_repair_rounds_reached" in reason


def test_can_repair_initially():
    b = _tracker()
    ok, _ = b.can_repair()
    assert ok is True


# ---------------------------------------------------------------------------
# Max tokens enforced
# ---------------------------------------------------------------------------


def test_token_budget_enforced():
    b = _tracker(max_tokens=500)
    b.record_usage(LLMUsage(total_tokens=600), is_repair=False)
    ok, reason = b.can_generate()
    assert ok is False
    assert "token_budget" in reason


def test_token_budget_not_exceeded_under_limit():
    b = _tracker(max_tokens=1000)
    b.record_usage(LLMUsage(total_tokens=999), is_repair=False)
    ok, _ = b.can_generate()
    assert ok is True


# ---------------------------------------------------------------------------
# Max cost enforced
# ---------------------------------------------------------------------------


def test_cost_budget_enforced():
    b = _tracker(max_cost_usd=0.10)
    b.record_usage(LLMUsage(total_tokens=100, estimated_cost_usd=0.20), is_repair=False)
    ok, reason = b.can_generate()
    assert ok is False
    assert "cost_budget" in reason


# ---------------------------------------------------------------------------
# Missing usage estimated conservatively
# ---------------------------------------------------------------------------


def test_missing_usage_estimated_from_tokens():
    """When total_tokens=0 but prompt/completion > 0, estimates conservatively from their sum."""
    b = _tracker(max_tokens=10_000)
    b.record_usage(LLMUsage(prompt_tokens=50, completion_tokens=25, total_tokens=0))
    # Conservative estimate: 50 + 25 = 75 tokens accumulated
    assert b.total_tokens == 75


def test_missing_all_usage_does_not_crash():
    b = _tracker()
    b.record_usage(LLMUsage())  # all zeros
    assert b.total_tokens == 0


# ---------------------------------------------------------------------------
# Budget exceeded stops further gateway calls
# ---------------------------------------------------------------------------


def test_budget_exceeded_flag_set():
    b = _tracker(max_tokens=100)
    b.record_usage(LLMUsage(total_tokens=200))
    assert b.exceeded is True


def test_budget_exceeded_blocks_both_generate_and_repair():
    b = _tracker(max_tokens=100)
    b.record_usage(LLMUsage(total_tokens=200))
    ok_gen, _ = b.can_generate()
    ok_rep, _ = b.can_repair()
    assert ok_gen is False
    assert ok_rep is False


def test_budget_exceeded_reason_preserved():
    b = _tracker(max_tokens=100)
    b.record_usage(LLMUsage(total_tokens=200))
    ok, reason = b.can_generate()
    assert ok is False
    assert reason  # non-empty


# ---------------------------------------------------------------------------
# reserve_estimated
# ---------------------------------------------------------------------------


def test_reserve_estimated_blocks_overflow():
    b = _tracker(max_tokens=1000)
    b.record_usage(LLMUsage(total_tokens=950))
    # estimate ~200 tokens for a 800-char prompt
    result = b.reserve_estimated("x" * 800)
    assert result is False
    assert b.exceeded is True


def test_reserve_estimated_allows_under_limit():
    b = _tracker(max_tokens=10_000)
    result = b.reserve_estimated("hello world")
    assert result is True


# ---------------------------------------------------------------------------
# to_dict
# ---------------------------------------------------------------------------


def test_budget_to_dict_shape():
    b = _tracker()
    b.record_usage(LLMUsage(total_tokens=300))
    d = b.to_dict()
    assert "total_tokens" in d
    assert "budget_exceeded" in d
    assert "candidates_generated" in d
    assert "repair_rounds_used" in d


# ---------------------------------------------------------------------------
# Accumulation counters
# ---------------------------------------------------------------------------


def test_candidates_generated_counter():
    b = _tracker()
    b.record_usage(LLMUsage(total_tokens=100), is_repair=False)
    b.record_usage(LLMUsage(total_tokens=100), is_repair=False)
    assert b.candidates_generated == 2


def test_repair_rounds_counter():
    b = _tracker()
    b.record_usage(LLMUsage(total_tokens=50), is_repair=True)
    assert b.repair_rounds_used == 1
