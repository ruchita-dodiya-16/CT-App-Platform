"""Unit tests for ai_runtime.context_window — per-agent truncation policy."""

from __future__ import annotations

import pytest

from ai_runtime.context_window import (
    TRUNCATION_POLICY,
    ContextPolicy,
    get_context_policy,
    trim_messages_for_context,
)

# ---------------------------------------------------------------------------
# Threat specialist no-truncation policy (old SDK parity)
# ---------------------------------------------------------------------------

_THREAT_SPECIALISTS = [
    "untrusted_input_flow",
    "authorization_invariant",
    "dangerous_capability",
    "runtime_exposure",
    "state_machine",
    "ai_surface",
    "integrity_boundary",
]


@pytest.mark.parametrize("specialist_key", _THREAT_SPECIALISTS)
def test_threat_specialist_has_no_truncation(specialist_key: str) -> None:
    """Each threat specialist must not truncate tool results (old SDK never did)."""
    policy = get_context_policy(specialist_key)
    assert policy.max_tool_result_chars is None, (
        f"{specialist_key!r} should have no truncation but got "
        f"max_tool_result_chars={policy.max_tool_result_chars}. "
        "Truncating file reads drops mid-file auth/sink logic and reduces recall."
    )


@pytest.mark.parametrize("specialist_key", _THREAT_SPECIALISTS)
def test_threat_specialist_policy_is_preserve(specialist_key: str) -> None:
    policy = get_context_policy(specialist_key)
    assert policy.strategy == "preserve"


# ---------------------------------------------------------------------------
# Other agents
# ---------------------------------------------------------------------------


def test_architecture_has_no_truncation() -> None:
    policy = get_context_policy("architecture")
    assert policy.max_tool_result_chars is None


def test_threat_modeler_has_no_truncation() -> None:
    policy = get_context_policy("threat_modeler")
    assert policy.max_tool_result_chars is None


def test_verification_engine_has_no_truncation() -> None:
    policy = get_context_policy("verification-engine")
    assert policy.max_tool_result_chars is None


def test_runtime_configuration_has_20k_policy() -> None:
    policy = get_context_policy("runtime-configuration")
    assert policy.max_tool_result_chars == 20_000


def test_default_fallback_is_20k() -> None:
    policy = get_context_policy("some_unknown_agent_xyz")
    assert policy.max_tool_result_chars == 20_000


# ---------------------------------------------------------------------------
# Truncation behaviour
# ---------------------------------------------------------------------------


def _make_tool_msg(content: str) -> dict:
    return {"role": "tool", "tool_call_id": "call_1", "content": content}


def _make_messages(count: int = 20, tool_content_size: int = 50_000) -> list[dict]:
    msgs: list[dict] = [
        {"role": "system", "content": "System prompt"},
        {"role": "user", "content": "User message"},
    ]
    for i in range(count):
        msgs.append({"role": "assistant", "content": f"turn {i}", "tool_calls": []})
        msgs.append(_make_tool_msg("x" * tool_content_size))
    return msgs


def test_trim_large_old_tool_results() -> None:
    """Old tool results above max_tool_result_chars must be truncated."""
    msgs = _make_messages(count=20, tool_content_size=60_000)
    trimmed = trim_messages_for_context(msgs, max_tool_result_chars=50_000, keep_recent_pairs=5)
    # The last keep_recent_pairs*2 messages are kept intact
    # Older tool messages should be truncated
    for msg in trimmed[2:-10]:
        if msg.get("role") == "tool":
            assert len(msg["content"]) <= 50_001, "Old tool result not truncated"


def test_recent_messages_preserved_intact() -> None:
    """The most recent keep_recent_pairs message pairs must not be truncated."""
    big = "y" * 100_000
    msgs = _make_messages(count=15, tool_content_size=0)
    # Overwrite last 3 tool messages with large content
    for i in range(-1, -7, -2):
        msgs[i]["content"] = big

    trimmed = trim_messages_for_context(msgs, max_tool_result_chars=20_000, keep_recent_pairs=3)
    # The last 3 tool messages (within keep_recent_pairs=3) must be untouched
    tool_msgs = [m for m in trimmed[-6:] if m.get("role") == "tool"]
    for msg in tool_msgs:
        assert msg["content"] == big, "Recent tool result was incorrectly truncated"


def test_no_truncation_when_none() -> None:
    """max_tool_result_chars=None means no truncation (architecture agent)."""
    big_content = "z" * 500_000
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "user"},
    ]
    for _ in range(5):
        msgs.append({"role": "assistant", "content": "a"})
        msgs.append(_make_tool_msg(big_content))

    trimmed = trim_messages_for_context(msgs, max_tool_result_chars=None, keep_recent_pairs=2)
    # All tool messages must be unchanged
    for msg in trimmed:
        if msg.get("role") == "tool":
            assert msg["content"] == big_content
