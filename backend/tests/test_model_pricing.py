"""Tests for services/metrics/model_pricing.py"""

import pytest

from services.metrics.model_pricing import (
    DEFAULT_PRICING,
    MODEL_PRICING,
    compute_cost_usd,
    get_model_rates,
    get_pricing,
)


class TestGetPricing:
    def test_known_model_exact_match(self):
        pricing = get_pricing("claude-sonnet-4-5")
        assert pricing["input_per_1m"] == 3.0
        assert pricing["output_per_1m"] == 15.0

    def test_known_model_with_provider_prefix(self):
        pricing = get_pricing("anthropic/claude-sonnet-4-5")
        assert pricing["input_per_1m"] == 3.0

    def test_known_model_gpt4o(self):
        pricing = get_pricing("gpt-4o")
        assert pricing["input_per_1m"] == 2.5
        assert pricing["output_per_1m"] == 10.0

    def test_known_model_gpt4o_mini(self):
        pricing = get_pricing("gpt-4o-mini")
        assert pricing["input_per_1m"] == 0.15

    def test_case_insensitive_match(self):
        pricing = get_pricing("CLAUDE-SONNET-4-5")
        assert pricing["input_per_1m"] == 3.0

    def test_unknown_model_returns_default(self):
        pricing = get_pricing("some-unknown-model-xyz-999")
        assert pricing == DEFAULT_PRICING

    def test_none_model_returns_default(self):
        pricing = get_pricing(None)
        assert pricing == DEFAULT_PRICING

    def test_empty_string_returns_default(self):
        pricing = get_pricing("")
        assert pricing == DEFAULT_PRICING

    def test_opus_model_more_expensive_than_haiku(self):
        opus = get_pricing("claude-opus-4-5")
        haiku = get_pricing("claude-haiku-3-5")
        assert opus["input_per_1m"] > haiku["input_per_1m"]
        assert opus["output_per_1m"] > haiku["output_per_1m"]

    def test_all_entries_have_required_keys(self):
        for model_id, pricing in MODEL_PRICING.items():
            assert "input_per_1m" in pricing, f"Missing input_per_1m for {model_id}"
            assert "output_per_1m" in pricing, f"Missing output_per_1m for {model_id}"
            assert pricing["input_per_1m"] >= 0
            assert pricing["output_per_1m"] >= 0

    def test_prefix_partial_match(self):
        # "claude-sonnet-4-5-20251231" should match "claude-sonnet-4-5" prefix
        pricing = get_pricing("claude-sonnet-4-5-20251231")
        assert pricing["input_per_1m"] == 3.0

    def test_versioned_alias_match(self):
        pricing = get_pricing("claude-sonnet-4-20250514")
        assert pricing is not None
        assert "input_per_1m" in pricing


class TestComputeCostUsd:
    def test_basic_cost_calculation(self):
        # 1M input + 1M output tokens with claude-sonnet-4-5 (3.0 + 15.0 per 1M)
        cost = compute_cost_usd("claude-sonnet-4-5", 1_000_000, 1_000_000)
        assert cost == pytest.approx(18.0, rel=1e-4)

    def test_zero_tokens(self):
        cost = compute_cost_usd("claude-sonnet-4-5", 0, 0)
        assert cost == 0.0

    def test_only_input_tokens(self):
        cost = compute_cost_usd("claude-sonnet-4-5", 1_000_000, None)
        assert cost == pytest.approx(3.0, rel=1e-4)

    def test_only_output_tokens(self):
        cost = compute_cost_usd("claude-sonnet-4-5", None, 1_000_000)
        assert cost == pytest.approx(15.0, rel=1e-4)

    def test_both_none_returns_none(self):
        cost = compute_cost_usd("claude-sonnet-4-5", None, None)
        assert cost is None

    def test_unknown_model_uses_default(self):
        cost_unknown = compute_cost_usd("unknown-model", 1_000_000, 1_000_000)
        cost_default = compute_cost_usd(None, 1_000_000, 1_000_000)
        assert cost_unknown == cost_default

    def test_small_token_count(self):
        # 1000 input + 500 output with gpt-4o-mini (0.15 + 0.6 per 1M)
        cost = compute_cost_usd("gpt-4o-mini", 1_000, 500)
        expected = (1_000 * 0.15 + 500 * 0.6) / 1_000_000
        assert cost == pytest.approx(expected, rel=1e-4)

    def test_result_rounded_to_6_decimals(self):
        cost = compute_cost_usd("claude-haiku-3", 123, 456)
        assert cost == round(cost, 6)

    def test_none_model_uses_default_pricing(self):
        cost_none = compute_cost_usd(None, 1000, 1000)
        cost_default = compute_cost_usd("nonexistent", 1000, 1000)
        assert cost_none == cost_default


class TestGetModelRates:
    def test_returns_tuple_of_two_floats(self):
        in_rate, out_rate = get_model_rates("claude-sonnet-4-5")
        assert in_rate == 3.0
        assert out_rate == 15.0

    def test_fallback_for_unknown(self):
        in_rate, out_rate = get_model_rates("no-such-model")
        assert in_rate == DEFAULT_PRICING["input_per_1m"]
        assert out_rate == DEFAULT_PRICING["output_per_1m"]
