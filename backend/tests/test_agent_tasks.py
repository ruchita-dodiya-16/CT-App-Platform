"""Tests for tasks.agent_tasks — async agent execution tasks."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib
from unittest.mock import MagicMock, patch


def _load_module():
    """Import agent_tasks with a fake celery app so the decorator passes through."""
    fake_celery = MagicMock()
    fake_celery.task = lambda **kw: lambda fn: fn
    with patch.dict("sys.modules", {"celery_app": MagicMock(celery=fake_celery)}):
        import tasks.agent_tasks as mod

        importlib.reload(mod)
        return mod


class TestRunPostGenerationValidation:
    def test_success_path(self):
        mod = _load_module()
        mock_result = MagicMock(success=True, elapsed_ms=120, errors=[])
        mock_result.data = {"follows_rules": True, "violations": []}
        mock_result.to_dict.return_value = {"success": True}
        with patch.object(mod, "__name__", mod.__name__):
            with patch("integrations.agent_runner.run_post_generation_safe", return_value=mock_result):
                out = mod.run_post_generation_validation("diff", 1, 2, trace_id="t1")
        assert out == {"success": True}

    def test_runner_failure(self):
        mod = _load_module()
        mock_result = MagicMock(success=False, errors=["timeout"])
        mock_result.to_dict.return_value = {"success": False, "errors": ["timeout"]}
        with patch("integrations.agent_runner.run_post_generation_safe", return_value=mock_result):
            out = mod.run_post_generation_validation("diff", 1, 2, trace_id="t2")
        assert out["success"] is False

    def test_exception_returns_error(self):
        mod = _load_module()
        with patch("integrations.agent_runner.run_post_generation_safe", side_effect=RuntimeError("boom")):
            out = mod.run_post_generation_validation("diff", 1, 2, trace_id="t3")
        assert out == {"success": False, "errors": ["Task-level failure"]}


class TestRunPreGenerationGuidance:
    def test_success_path(self):
        mod = _load_module()
        mock_result = MagicMock(success=True, elapsed_ms=80, errors=[])
        mock_result.data = {"has_guidance": True}
        mock_result.to_dict.return_value = {"success": True}
        with patch("integrations.agent_runner.run_pre_generation_safe", return_value=mock_result):
            out = mod.run_pre_generation_guidance("prompt", 1, 2, trace_id="t4")
        assert out == {"success": True}

    def test_exception_returns_error(self):
        mod = _load_module()
        with patch("integrations.agent_runner.run_pre_generation_safe", side_effect=Exception("fail")):
            out = mod.run_pre_generation_guidance("prompt", 1, 2, trace_id="t5")
        assert out == {"success": False, "errors": ["Task-level failure"]}
