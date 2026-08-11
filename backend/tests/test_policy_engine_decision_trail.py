"""Unit tests for Agent Decision Trail additions in PolicyEngine.

Covers:
  - Module-level event-type constants (defined once, not per-call)
  - _build_payload_summary() tool_input capture for MCP events
  - prompt_text stored only for prompt events (with truncation)
  - code_snippet stored only for edit events (with truncation)
  - exit_code stored for all events
  - thought_summary stored only for afterAgentThought (with truncation)
  - generation_outcome set via infer_outcome() on every trace
  - link_trace_to_commit() called when commit_sha is present
  - No duplicate calls when commit_sha absent
"""

from unittest.mock import MagicMock, call, patch

import pytest

from database.models.governance_models import AgentTrace
from services.governance.policy_engine import (
    _EDIT_EVENTS,
    _MCP_TOOL_EVENTS,
    _PROMPT_EVENTS,
    _THOUGHT_EVENTS,
    PolicyEngine,
    _build_payload_summary,
)

# ── Module-level constants ────────────────────────────────────────────────────


class TestModuleLevelConstants:
    def test_prompt_events_contains_expected_values(self):
        assert "beforeSubmitPrompt" in _PROMPT_EVENTS
        assert "UserPromptSubmit" in _PROMPT_EVENTS

    def test_edit_events_contains_expected_values(self):
        assert "afterFileEdit" in _EDIT_EVENTS
        assert "PostToolUse" in _EDIT_EVENTS
        assert "PostToolUseFailure" in _EDIT_EVENTS

    def test_thought_events_contains_expected_values(self):
        assert "afterAgentThought" in _THOUGHT_EVENTS

    def test_mcp_tool_events_contains_expected_values(self):
        assert "PostToolUse" in _MCP_TOOL_EVENTS
        assert "afterShellExecution" in _MCP_TOOL_EVENTS

    def test_constants_are_frozensets(self):
        for const in [_PROMPT_EVENTS, _EDIT_EVENTS, _THOUGHT_EVENTS, _MCP_TOOL_EVENTS]:
            assert isinstance(const, frozenset)


# ── _build_payload_summary ────────────────────────────────────────────────────


class TestBuildPayloadSummary:
    def test_always_includes_command_and_file_path(self):
        summary = _build_payload_summary({"command": "ls /", "file_path": "/src/x.py"}, "beforeSubmitPrompt")
        assert summary["command"] == "ls /"
        assert summary["file_path"] == "/src/x.py"

    def test_mcp_event_includes_tool_input_truncated(self):
        long_input = "x" * 3000
        summary = _build_payload_summary({"tool_input": long_input}, "PostToolUse")
        assert "tool_input" in summary
        assert len(summary["tool_input"]) == 2000

    def test_mcp_event_no_tool_input_key_absent(self):
        summary = _build_payload_summary({}, "PostToolUse")
        assert "tool_input" not in summary

    def test_non_mcp_event_tool_input_not_captured(self):
        summary = _build_payload_summary({"tool_input": "some-input"}, "beforeSubmitPrompt")
        assert "tool_input" not in summary

    @pytest.mark.parametrize("event_type", ["PostToolUse", "PostToolUseFailure", "PreToolUse", "afterShellExecution"])
    def test_all_mcp_events_capture_tool_input(self, event_type):
        summary = _build_payload_summary({"tool_input": "abc"}, event_type)
        assert "tool_input" in summary


# ── PolicyEngine content capture (Layer 1) ───────────────────────────────────

SHARED_PATCHES = [
    "services.governance.policy_engine.upsert_session",
    "services.governance.policy_engine.PolicyEngine._get_org_patterns",
    "services.governance.policy_engine.PolicyEngine._find_retry_parent",
    "services.governance.data_manager.GovernanceDataManager.get_policies",
    "services.governance.policy_engine.link_trace_to_commit",
    "services.governance.policy_engine.link_trace_to_session",
    "services.governance.policy_engine.link_trace_to_file_edit",
    "services.governance.policy_engine.link_trace_to_tool_use",
    "services.governance.policy_engine.PolicyEngine._dispatch_ai_enrichment",
]


def _make_db():
    db = MagicMock()
    db.flush = MagicMock()
    db.commit = MagicMock()
    db.refresh = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None

    added_traces = []

    def _capture_add(obj):
        if isinstance(obj, AgentTrace):
            obj.id = 1  # simulate flush assigning PK
            added_traces.append(obj)

    db.add.side_effect = _capture_add
    db._captured_traces = added_traces
    return db


def _run_analyze(event_type, extra_payload=None):
    """Helper: run PolicyEngine.analyze() with minimal mocks, return (trace, db).

    PolicyEngine.analyze() takes event_type as a separate keyword argument
    (not inside the payload dict), so we pass it explicitly here.
    """
    payload = {
        "agent_name": "test-agent",
        "ide_source": "cursor",
        "repo_name": "org/repo",
        "branch_name": "feature/test",
        "commit_sha": "abc1234def",
        "conversation_id": "conv-test-001",
        "workspace_path": "/workspace",
        "model_id": "claude-opus-4",
        "prompt_hash": "a" * 64,
    }
    if extra_payload:
        payload.update(extra_payload)

    db = _make_db()

    with (
        patch("services.governance.policy_engine.upsert_session"),
        patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None),
        patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None),
        patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[]),
        patch("services.governance.policy_engine.link_trace_to_commit") as mock_commit_link,
        patch("services.governance.policy_engine.link_trace_to_session"),
        patch("services.governance.policy_engine.link_trace_to_file_edit"),
        patch("services.governance.policy_engine.link_trace_to_tool_use"),
        patch("services.governance.policy_engine.PolicyEngine._dispatch_ai_enrichment"),
    ):
        PolicyEngine.analyze(
            db=db,
            org_id=1,
            user_id=1,
            event_type=event_type,  # separate kwarg, not in payload
            payload=payload,
        )
    trace = db._captured_traces[0] if db._captured_traces else None
    return trace, db, mock_commit_link


class TestPromptTextCapture:
    def test_stored_for_before_submit_prompt(self):
        trace, _, _ = _run_analyze(
            "beforeSubmitPrompt",
            {"prompt": "Refactor the auth module to use JWT"},
        )
        assert trace is not None
        assert trace.prompt_text == "Refactor the auth module to use JWT"

    def test_stored_for_user_prompt_submit(self):
        trace, _, _ = _run_analyze(
            "UserPromptSubmit",
            {"prompt": "Add unit tests for payment service"},
        )
        assert trace.prompt_text == "Add unit tests for payment service"

    def test_not_stored_for_file_edit(self):
        trace, _, _ = _run_analyze(
            "afterFileEdit",
            {"prompt": "some prompt"},
        )
        assert trace.prompt_text is None

    def test_truncated_to_4000_chars(self):
        long_prompt = "A" * 5000
        trace, _, _ = _run_analyze("beforeSubmitPrompt", {"prompt": long_prompt})
        assert trace.prompt_text is not None
        assert len(trace.prompt_text) == 4000

    def test_empty_prompt_stores_none(self):
        trace, _, _ = _run_analyze("beforeSubmitPrompt", {"prompt": ""})
        assert trace.prompt_text is None


class TestCodeSnippetCapture:
    def test_stored_for_after_file_edit(self):
        trace, _, _ = _run_analyze(
            "afterFileEdit",
            {"code_snippet": "def foo(): return 42"},
        )
        assert trace.code_snippet == "def foo(): return 42"

    def test_stored_for_post_tool_use(self):
        trace, _, _ = _run_analyze(
            "PostToolUse",
            {"code_snippet": "class AuthService:\n    pass"},
        )
        assert trace.code_snippet == "class AuthService:\n    pass"

    def test_not_stored_for_prompt_event(self):
        trace, _, _ = _run_analyze(
            "beforeSubmitPrompt",
            {"code_snippet": "some code"},
        )
        assert trace.code_snippet is None

    def test_truncated_to_8000_chars(self):
        long_snippet = "x" * 10_000
        trace, _, _ = _run_analyze("afterFileEdit", {"code_snippet": long_snippet})
        assert trace.code_snippet is not None
        assert len(trace.code_snippet) == 8000


class TestExitCodeCapture:
    def test_zero_exit_code_stored(self):
        trace, _, _ = _run_analyze("afterShellExecution", {"exit_code": 0})
        assert trace.exit_code == 0

    def test_nonzero_exit_code_stored(self):
        trace, _, _ = _run_analyze("afterShellExecution", {"exit_code": 1})
        assert trace.exit_code == 1

    def test_none_exit_code_stored_as_none(self):
        trace, _, _ = _run_analyze("afterShellExecution")
        assert trace.exit_code is None

    def test_exit_code_stored_for_any_event(self):
        trace, _, _ = _run_analyze("beforeSubmitPrompt", {"exit_code": 127})
        assert trace.exit_code == 127


class TestThoughtSummaryCapture:
    def test_stored_from_code_snippet_for_thought_event(self):
        trace, _, _ = _run_analyze(
            "afterAgentThought",
            {"code_snippet": "I should refactor the auth service first"},
        )
        assert trace.thought_summary == "I should refactor the auth service first"

    def test_stored_from_prompt_for_thought_event(self):
        trace, _, _ = _run_analyze(
            "afterAgentThought",
            {"prompt": "thinking: check for null pointer"},
        )
        assert trace.thought_summary == "thinking: check for null pointer"

    def test_truncated_to_500_chars(self):
        trace, _, _ = _run_analyze(
            "afterAgentThought",
            {"code_snippet": "T" * 600},
        )
        assert trace.thought_summary is not None
        assert len(trace.thought_summary) == 500

    def test_not_stored_for_file_edit(self):
        trace, _, _ = _run_analyze(
            "afterFileEdit",
            {"code_snippet": "some code"},
        )
        assert trace.thought_summary is None


class TestGenerationOutcomeCapture:
    def test_accepted_for_prompt_event(self):
        trace, _, _ = _run_analyze("beforeSubmitPrompt", {"prompt": "do something"})
        assert trace.generation_outcome == "accepted"

    def test_failed_for_nonzero_exit_code(self):
        trace, _, _ = _run_analyze("afterShellExecution", {"exit_code": 1})
        assert trace.generation_outcome == "failed"

    def test_none_for_file_edit_allow(self):
        trace, _, _ = _run_analyze("afterFileEdit")
        assert trace.generation_outcome is None


class TestCommitEdgeWiring:
    def test_commit_edge_called_when_sha_present(self):
        _, db, mock_commit_link = _run_analyze(
            "afterFileEdit",
            {"commit_sha": "abc1234", "branch_name": "feature/x"},
        )
        mock_commit_link.assert_called_once()
        kwargs = mock_commit_link.call_args.kwargs
        assert kwargs["commit_sha"] == "abc1234"
        assert kwargs["branch_name"] == "feature/x"

    def test_commit_edge_not_called_when_sha_absent(self):
        payload = {
            "agent_name": "test-agent",
            "ide_source": "cursor",
            "repo_name": "org/repo",
            "branch_name": "main",
            "conversation_id": "conv-001",
            "workspace_path": "/workspace",
            "model_id": "claude-opus-4",
            "prompt_hash": "a" * 64,
            # no commit_sha key
        }
        db = _make_db()
        with (
            patch("services.governance.policy_engine.upsert_session"),
            patch("services.governance.policy_engine.PolicyEngine._get_org_patterns", return_value=None),
            patch("services.governance.policy_engine.PolicyEngine._find_retry_parent", return_value=None),
            patch("services.governance.data_manager.GovernanceDataManager.get_policies", return_value=[]),
            patch("services.governance.policy_engine.link_trace_to_commit") as mock_commit_link,
            patch("services.governance.policy_engine.link_trace_to_session"),
            patch("services.governance.policy_engine.link_trace_to_file_edit"),
            patch("services.governance.policy_engine.link_trace_to_tool_use"),
            patch("services.governance.policy_engine.PolicyEngine._dispatch_ai_enrichment"),
        ):
            PolicyEngine.analyze(
                db=db,
                org_id=1,
                user_id=1,
                event_type="afterFileEdit",
                payload=payload,
            )

        mock_commit_link.assert_not_called()
