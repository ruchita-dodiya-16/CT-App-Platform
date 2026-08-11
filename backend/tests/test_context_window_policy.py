"""
Tests for the per-agent context window truncation policy (Phase 2).

Verifies:
  - Architecture agent gets no truncation (max_tool_result_chars=None)
  - Threat modeler + specialists get no truncation (old SDK parity)
  - Verification gets no truncation
  - Default / unknown agents get 20k chars
  - head_tail truncation keeps beginning and end
  - trim_messages_for_context truncates old messages but not recent ones
"""

from __future__ import annotations

import pytest

from ai_runtime.context_window import (
    TRUNCATION_POLICY,
    ContextPolicy,
    _apply_head_tail,
    get_context_policy,
    trim_messages_for_context,
)


class TestGetContextPolicy:
    def test_architecture_no_truncation(self):
        policy = get_context_policy("architecture")
        assert policy.max_tool_result_chars is None
        assert policy.strategy == "preserve"

    def test_threat_modeler_no_truncation(self):
        policy = get_context_policy("threat_modeler")
        assert policy.max_tool_result_chars is None

    def test_verification_engine_no_truncation(self):
        policy = get_context_policy("verification-engine")
        assert policy.max_tool_result_chars is None

    def test_verification_alias_no_truncation(self):
        policy = get_context_policy("verification")
        assert policy.max_tool_result_chars is None

    def test_runtime_config_20k(self):
        policy = get_context_policy("runtime-configuration")
        assert policy.max_tool_result_chars == 20_000

    def test_unknown_agent_default_20k(self):
        policy = get_context_policy("totally_unknown_agent")
        assert policy.max_tool_result_chars == 20_000

    def test_default_key_in_policy(self):
        assert "_default" in TRUNCATION_POLICY
        assert TRUNCATION_POLICY["_default"].max_tool_result_chars == 20_000


class TestApplyHeadTail:
    def test_short_string_unchanged(self):
        text = "Short content"
        assert _apply_head_tail(text, 1000) == text

    def test_long_string_is_truncated(self):
        text = "A" * 10000
        result = _apply_head_tail(text, 1000)
        assert len(result) < len(text)
        assert "omitted" in result

    def test_keeps_head_and_tail(self):
        text = "START" + ("X" * 10000) + "END"
        result = _apply_head_tail(text, 100)
        assert "START" in result
        assert "END" in result

    def test_exactly_at_limit_unchanged(self):
        text = "A" * 500
        assert _apply_head_tail(text, 500) == text


class TestTrimMessagesForContext:
    def _make_messages(self, n_tool_results: int, chars_each: int) -> list[dict]:
        msgs = [
            {"role": "system", "content": "You are an agent."},
            {"role": "user", "content": "Analyze this codebase."},
        ]
        for i in range(n_tool_results):
            msgs.append({"role": "assistant", "content": f"Calling tool {i}", "tool_calls": []})
            msgs.append(
                {
                    "role": "tool",
                    "tool_call_id": f"call_{i}",
                    "name": "read_file",
                    "content": "X" * chars_each,
                }
            )
        return msgs

    def test_architecture_agent_no_truncation(self):
        """Architecture agent: large tool results pass through untruncated."""
        policy = get_context_policy("architecture")
        messages = self._make_messages(n_tool_results=5, chars_each=100_000)

        trimmed = trim_messages_for_context(
            messages,
            max_tool_result_chars=policy.max_tool_result_chars,
            keep_recent_pairs=2,
        )
        # All tool result contents must be intact
        for msg in trimmed:
            if msg.get("role") == "tool":
                assert len(msg["content"]) == 100_000, "Architecture agent must not truncate"

    def test_default_agent_truncates_old_results(self):
        """Default policy (20k): old tool results are trimmed."""
        policy = get_context_policy("unknown_agent")
        messages = self._make_messages(n_tool_results=8, chars_each=50_000)

        trimmed = trim_messages_for_context(
            messages,
            max_tool_result_chars=policy.max_tool_result_chars,
            keep_recent_pairs=2,
        )
        old_tool_msgs = [
            m
            for m in trimmed[: len(trimmed) - 4]  # all but last 2 pairs
            if m.get("role") == "tool"
        ]
        for msg in old_tool_msgs:
            assert len(msg.get("content", "")) <= 20_000 + 100, "Old tool results should be trimmed to ~20k chars"

    def test_verification_agent_no_truncation(self):
        """Verification agent: all tool results pass through untruncated."""
        policy = get_context_policy("verification-engine")
        messages = self._make_messages(n_tool_results=4, chars_each=50_000)

        trimmed = trim_messages_for_context(
            messages,
            max_tool_result_chars=policy.max_tool_result_chars,
            keep_recent_pairs=2,
        )
        for msg in trimmed:
            if msg.get("role") == "tool":
                assert len(msg["content"]) == 50_000, "Verification agent must not truncate"

    def test_small_messages_unchanged(self):
        """Messages smaller than limit pass through unchanged."""
        messages = self._make_messages(n_tool_results=3, chars_each=500)
        trimmed = trim_messages_for_context(messages, max_tool_result_chars=20_000)
        for msg in trimmed:
            if msg.get("role") == "tool":
                assert msg["content"] == "X" * 500
