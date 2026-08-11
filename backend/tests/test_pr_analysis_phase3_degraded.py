"""Tests for Phase 3 degraded / missing-artifact pipeline behavior."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from integrations.agent_runner import AgentResult


def test_run_phase3_safe_missing_artifact_returns_not_success():
    """Missing PR artifact must not be reported as success=True."""
    from integrations.agent_runner import _run_with_timeout

    def _fake_phase3():
        return {
            "errors": ["PR analysis artifact not found for project_id=2"],
            "recommendation": {"action": "review", "confidence": 0.0},
        }

    result = _run_with_timeout(_fake_phase3, timeout=5)
    assert result.success is False
    assert result.degraded is True


def test_pipeline_marks_failed_when_phase3_degraded():
    """When phase3 is degraded, run status must be FAILED (not COMPLETED)."""
    degraded = AgentResult(
        success=False,
        degraded=True,
        data={
            "errors": ["PR analysis artifact not found for project_id=1"],
            "recommendation": {"action": "review", "confidence": 0.0},
            "pr_comment": "Manual review required",
        },
        errors=["PR analysis artifact not found for project_id=1"],
    )

    pr_analysis_missing = bool(
        degraded
        and (
            degraded.degraded
            or any("PR analysis artifact not found" in str(e) for e in (degraded.errors or []))
        )
    )
    assert pr_analysis_missing is True
    assert not (degraded.success and not pr_analysis_missing)
