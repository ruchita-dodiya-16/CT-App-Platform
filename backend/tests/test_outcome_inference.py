"""Unit tests for services.metrics.outcome_inference.

Covers every inference rule and edge case so that future changes to
event-type sets or rule ordering cause explicit test failures rather
than silent regressions in generation_outcome values.
"""

import pytest

from services.metrics.outcome_inference import (
    _PROMPT_EVENTS,
    _STOP_EVENTS,
    OUTCOME_ABANDONED,
    OUTCOME_ACCEPTED,
    OUTCOME_BLOCKED,
    OUTCOME_COMPLETED,
    OUTCOME_FAILED,
    infer_outcome,
)

# ── Rule 1: policy block ──────────────────────────────────────────────────────


class TestRuleBlock:
    def test_block_verdict_returns_blocked(self):
        result = infer_outcome("beforeSubmitPrompt", "block")
        assert result == OUTCOME_BLOCKED

    def test_block_overrides_non_zero_exit_code(self):
        """Policy block is highest priority — exit_code doesn't change it."""
        result = infer_outcome("afterShellExecution", "block", exit_code=1)
        assert result == OUTCOME_BLOCKED

    def test_block_overrides_error_tool_output(self):
        result = infer_outcome("PostToolUse", "block", tool_output_summary="err:Error:42b")
        assert result == OUTCOME_BLOCKED

    def test_warn_verdict_does_not_block(self):
        result = infer_outcome("beforeSubmitPrompt", "warn")
        assert result != OUTCOME_BLOCKED


# ── Rule 2: non-zero exit code ───────────────────────────────────────────────


class TestRuleExitCode:
    def test_nonzero_exit_code_returns_failed(self):
        assert infer_outcome("afterShellExecution", "allow", exit_code=1) == OUTCOME_FAILED
        assert infer_outcome("afterShellExecution", "allow", exit_code=127) == OUTCOME_FAILED
        assert infer_outcome("PostToolUse", "allow", exit_code=-1) == OUTCOME_FAILED

    def test_zero_exit_code_is_not_failed(self):
        result = infer_outcome("afterShellExecution", "allow", exit_code=0)
        assert result != OUTCOME_FAILED

    def test_none_exit_code_is_not_failed(self):
        result = infer_outcome("afterShellExecution", "allow", exit_code=None)
        assert result != OUTCOME_FAILED

    def test_exit_code_with_warn_verdict_still_failed(self):
        """Failure is determined by exit code, not verdict."""
        result = infer_outcome("afterShellExecution", "warn", exit_code=1)
        assert result == OUTCOME_FAILED


# ── Rule 3: tool output signals error ────────────────────────────────────────


class TestRuleToolOutput:
    def test_err_prefix_returns_failed(self):
        result = infer_outcome("PostToolUse", "allow", tool_output_summary="err:Error:42b")
        assert result == OUTCOME_FAILED

    def test_err_prefix_various_formats(self):
        for summary in ["err:", "err:Timeout:0b", "err:CalledProcessError:1kb"]:
            assert infer_outcome("PostToolUse", "allow", tool_output_summary=summary) == OUTCOME_FAILED

    def test_ok_prefix_is_not_failed(self):
        result = infer_outcome("PostToolUse", "allow", tool_output_summary="ok:1024b")
        assert result != OUTCOME_FAILED

    def test_none_tool_output_is_not_failed(self):
        result = infer_outcome("PostToolUse", "allow", tool_output_summary=None)
        assert result != OUTCOME_FAILED

    def test_empty_tool_output_is_not_failed(self):
        result = infer_outcome("PostToolUse", "allow", tool_output_summary="")
        assert result != OUTCOME_FAILED

    def test_15_passed_string_is_not_failed(self):
        """Regression: test runner output should never be mistaken for an error."""
        result = infer_outcome(
            "PostToolUse",
            "allow",
            tool_output_summary="ok:15 passed, 0 failed:2048b",
        )
        assert result != OUTCOME_FAILED


# ── Rule 4: user-initiated stop/cancel ───────────────────────────────────────


class TestRuleAbandoned:
    @pytest.mark.parametrize(
        "stop_status",
        [
            "user_stopped",
            "cancelled",
            "user_cancelled",
        ],
    )
    def test_cancel_stop_status_returns_abandoned(self, stop_status):
        result = infer_outcome("sessionEnd", "allow", stop_status=stop_status)
        assert result == OUTCOME_ABANDONED

    def test_completed_stop_status_is_not_abandoned(self):
        result = infer_outcome("sessionEnd", "allow", stop_status="completed")
        assert result != OUTCOME_ABANDONED

    def test_none_stop_status_is_not_abandoned(self):
        result = infer_outcome("sessionEnd", "allow", stop_status=None)
        assert result != OUTCOME_ABANDONED


# ── Rule 5: clean stop event ─────────────────────────────────────────────────


class TestRuleCompleted:
    @pytest.mark.parametrize("event_type", list(_STOP_EVENTS))
    def test_all_stop_events_with_allow_return_completed(self, event_type):
        result = infer_outcome(event_type, "allow")
        assert result == OUTCOME_COMPLETED

    def test_stop_event_with_warn_verdict_is_not_completed(self):
        result = infer_outcome("sessionEnd", "warn")
        assert result != OUTCOME_COMPLETED

    def test_non_stop_event_is_not_completed(self):
        result = infer_outcome("afterFileEdit", "allow")
        assert result != OUTCOME_COMPLETED


# ── Rule 6: prompt event accepted ────────────────────────────────────────────


class TestRuleAccepted:
    @pytest.mark.parametrize("event_type", list(_PROMPT_EVENTS))
    def test_prompt_event_with_allow_returns_accepted(self, event_type):
        result = infer_outcome(event_type, "allow")
        assert result == OUTCOME_ACCEPTED

    def test_prompt_event_with_block_returns_blocked_not_accepted(self):
        result = infer_outcome("beforeSubmitPrompt", "block")
        assert result == OUTCOME_BLOCKED
        assert result != OUTCOME_ACCEPTED

    def test_prompt_event_with_warn_is_not_accepted(self):
        result = infer_outcome("beforeSubmitPrompt", "warn")
        assert result != OUTCOME_ACCEPTED


# ── Rule 7: unknown (None) ────────────────────────────────────────────────────


class TestRuleUnknown:
    def test_file_edit_allow_returns_none(self):
        assert infer_outcome("afterFileEdit", "allow") is None

    def test_session_start_allow_returns_none(self):
        assert infer_outcome("sessionStart", "allow") is None

    def test_unknown_event_allow_returns_none(self):
        assert infer_outcome("someNewFutureEvent", "allow") is None


# ── Rule priority ordering ────────────────────────────────────────────────────


class TestRulePriority:
    def test_block_wins_over_exit_code(self):
        assert infer_outcome("afterShellExecution", "block", exit_code=1) == OUTCOME_BLOCKED

    def test_exit_code_wins_over_tool_output(self):
        """exit_code rule (2) fires before tool_output rule (3)."""
        result = infer_outcome(
            "PostToolUse",
            "allow",
            exit_code=1,
            tool_output_summary="ok:1024b",
        )
        assert result == OUTCOME_FAILED

    def test_abandoned_wins_over_completed(self):
        """stop_status=user_stopped on a stop event → abandoned, not completed."""
        result = infer_outcome("sessionEnd", "allow", stop_status="user_stopped")
        assert result == OUTCOME_ABANDONED


# ── Outcome constant values ───────────────────────────────────────────────────


class TestOutcomeConstants:
    """Verify that refactoring the string values is an explicit change."""

    def test_constant_values(self):
        assert OUTCOME_BLOCKED == "blocked"
        assert OUTCOME_FAILED == "failed"
        assert OUTCOME_ABANDONED == "abandoned"
        assert OUTCOME_COMPLETED == "completed"
        assert OUTCOME_ACCEPTED == "accepted"
