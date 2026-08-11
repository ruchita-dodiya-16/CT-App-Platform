"""Unit tests for langgraph_runtime helper functions."""

from __future__ import annotations

from ai_runtime.langgraph_runtime import (
    _batch_tool_progress_signature,
    _is_exploration_only_tool_batch,
    _loop_recovery_user_message,
    _resolve_result_text,
    _threat_modeler_delegation_incomplete,
)
from ai_runtime.schemas import AgentRequest


def test_resolve_result_text_prefers_final_assistant_without_tools() -> None:
    state = {
        "result_text": "Now let me examine the configuration files:",
        "messages": [
            {"role": "user", "content": "analyze"},
            {
                "role": "assistant",
                "content": "Now let me examine the configuration files:",
                "tool_calls": [{"id": "1", "type": "function", "function": {"name": "vfs_read_file"}}],
            },
            {"role": "tool", "tool_call_id": "1", "content": "file contents"},
            {
                "role": "assistant",
                "content": '{"schema_version": "threat_candidate.v1", "findings": []}',
            },
        ],
    }
    assert "threat_candidate" in _resolve_result_text(state)


def test_resolve_result_text_falls_back_to_stored() -> None:
    state = {
        "result_text": "partial output",
        "messages": [{"role": "user", "content": "go"}],
    }
    assert _resolve_result_text(state) == "partial output"


def test_is_exploration_only_tool_batch() -> None:
    assert _is_exploration_only_tool_batch([{"name": "vfs_read_files_batch"}])
    assert _is_exploration_only_tool_batch([{"name": "vfs_glob"}, {"name": "Grep"}])
    assert not _is_exploration_only_tool_batch(
        [{"name": "vfs_read_files_batch"}, {"name": "mcp__patools__save_analysis_artifact"}]
    )


def test_batch_tool_progress_signature_distinguishes_sub_agents() -> None:
    first = _batch_tool_progress_signature(
        [
            {
                "name": "Task",
                "arguments": '{"agent_name": "UntrustedInputFlow", "task_description": "a"}',
            }
        ]
    )
    second = _batch_tool_progress_signature(
        [
            {
                "name": "Task",
                "arguments": '{"agent_name": "AuthorizationInvariant", "task_description": "b"}',
            }
        ]
    )
    assert first != second
    assert "UntrustedInputFlow" in first
    assert "AuthorizationInvariant" in second


def test_threat_modeler_loop_recovery_prompts_delegation_not_save() -> None:
    request = AgentRequest(agent_key="threat_modeler", system_prompt="", user_prompt="")
    sub_specs = {
        "untrusted_input_flow": None,  # type: ignore[arg-type]
        "authorization_invariant": None,  # type: ignore[arg-type]
    }
    state = {"sub_results": {"untrusted_input_flow": "done"}}
    assert _threat_modeler_delegation_incomplete(request, state, sub_specs)  # type: ignore[arg-type]
    msg = _loop_recovery_user_message(request, state, sub_specs)  # type: ignore[arg-type]
    assert "authorization_invariant" in msg
    assert "Do NOT save threat_model.json" in msg
    assert "mcp__patools__save_analysis_artifact" not in msg
