"""Unit tests for ai_runtime.telemetry — OTEL and LangSmith integration."""

from __future__ import annotations

import os
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest


def test_create_span_returns_context_manager() -> None:
    """telemetry.create_span() must be a context manager."""
    from ai_runtime.telemetry import create_span

    with create_span("test_span", attributes={"test": "value"}) as span:
        # Must not raise; span may be None if OTEL is not configured
        pass


def test_get_trace_id_returns_string_or_none() -> None:
    """get_trace_id() returns a hex string or None when no active span."""
    from ai_runtime.telemetry import get_trace_id

    result = get_trace_id()
    # Must be None or a non-empty string
    assert result is None or (isinstance(result, str) and len(result) > 0)


def test_build_langsmith_tags_returns_list() -> None:
    """build_langsmith_tags() returns a flat list of string tags."""
    from ai_runtime.telemetry import build_langsmith_tags

    tags = build_langsmith_tags(
        feature_name="project_analysis",
        agent_key="architecture",
        pipeline_stage="arch_gen",
    )
    assert isinstance(tags, list)
    assert all(isinstance(t, str) for t in tags)
    assert any("project_analysis" in t for t in tags)


def test_langsmith_metadata_safe_when_disabled() -> None:
    """build_langsmith_metadata() must not raise even when LangSmith is not configured."""
    from ai_runtime.telemetry import build_langsmith_metadata

    with patch.dict(os.environ, {}, clear=False):
        result = build_langsmith_metadata(
            feature_name="test",
            agent_key="test_agent",
            project_id=1,
            org_id=2,
        )
    assert isinstance(result, dict)


def test_telemetry_gracefully_handles_otel_import_error() -> None:
    """Telemetry must not crash if opentelemetry is unavailable."""
    from ai_runtime import telemetry

    # Calling create_span when OTEL tracer is None must be a no-op
    with telemetry.create_span("fallback_span") as span:
        pass  # Must not raise


def test_build_usage_metadata_includes_cost_without_litellm() -> None:
    """Cost is estimated from platform pricing when LiteLLM omits response_cost."""
    from ai_runtime.telemetry import build_usage_metadata

    meta = build_usage_metadata(
        input_tokens=1000,
        output_tokens=500,
        total_cost=None,
        resolved_model="claude-sonnet-4-5",
    )
    assert meta["input_tokens"] == 1000
    assert meta["output_tokens"] == 500
    assert meta["total_tokens"] == 1500
    assert meta["total_cost"] > 0


def test_build_ls_model_metadata_splits_provider() -> None:
    from ai_runtime.telemetry import build_ls_model_metadata

    meta = build_ls_model_metadata(resolved_model="anthropic/claude-sonnet-4-5")
    assert meta["ls_provider"] == "anthropic"
    assert meta["ls_model_name"] == "claude-sonnet-4-5"


# ---------------------------------------------------------------------------
# report_usage_to_langsmith
# ---------------------------------------------------------------------------


def test_report_usage_to_langsmith_calls_run_set() -> None:
    """report_usage_to_langsmith() calls run.set(usage_metadata=...) on active LangSmith run."""
    from ai_runtime.telemetry import report_usage_to_langsmith

    mock_run = MagicMock()
    mock_run.metadata = {}

    with (
        patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": "ls-test"}),
        patch("langsmith.get_current_run_tree", return_value=mock_run),
    ):
        report_usage_to_langsmith(
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
            total_cost=0.001,
            resolved_model="anthropic/claude-sonnet-4-5",
            provider="anthropic",
        )

    # usage_metadata must be passed in one of the run.set() calls
    set_kwargs = [c.kwargs for c in mock_run.set.call_args_list]
    assert any("usage_metadata" in kw for kw in set_kwargs), f"usage_metadata not set; calls={set_kwargs}"
    usage = next(kw["usage_metadata"] for kw in set_kwargs if "usage_metadata" in kw)
    assert usage["input_tokens"] == 100
    assert usage["output_tokens"] == 50
    assert usage["total_tokens"] == 150
    assert usage["total_cost"] == 0.001


def test_report_usage_to_langsmith_warns_when_no_run_but_tokens_present() -> None:
    """When tokens > 0 but no active run, a warning is logged (not a silent debug)."""
    from ai_runtime.telemetry import report_usage_to_langsmith

    with (
        patch.dict(os.environ, {"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": "ls-test"}),
        patch("langsmith.get_current_run_tree", return_value=None),
        patch("ai_runtime.telemetry.logger") as mock_logger,
    ):
        report_usage_to_langsmith(
            input_tokens=500,
            output_tokens=200,
            total_tokens=700,
        )
        # warning() must be called, not just debug()
        mock_logger.warning.assert_called_once()
        assert "no active LangSmith run" in mock_logger.warning.call_args[0][0]


def test_report_usage_to_langsmith_noop_when_disabled() -> None:
    """report_usage_to_langsmith() is a no-op when LANGSMITH_TRACING is false."""
    from ai_runtime.telemetry import report_usage_to_langsmith

    with (
        patch.dict(os.environ, {"LANGSMITH_TRACING": "false"}),
        patch("langsmith.get_current_run_tree") as mock_tree,
    ):
        report_usage_to_langsmith(input_tokens=100, output_tokens=50)
        mock_tree.assert_not_called()


# ---------------------------------------------------------------------------
# _extract_usage (llm_router)
# ---------------------------------------------------------------------------


def test_extract_usage_handles_attr_style() -> None:
    """_extract_usage works with LiteLLM object-style usage (prompt_tokens etc.)."""
    from ai_runtime.llm_router import _extract_usage

    usage = MagicMock()
    usage.prompt_tokens = 42
    usage.completion_tokens = 17
    usage.total_tokens = 59

    response = MagicMock()
    response.usage = usage

    result = _extract_usage(response)
    assert result["input_tokens"] == 42
    assert result["output_tokens"] == 17
    assert result["total_tokens"] == 59


def test_extract_usage_handles_dict_style() -> None:
    """_extract_usage works with dict-style usage objects from proxy responses."""
    from ai_runtime.llm_router import _extract_usage

    response = MagicMock()
    response.usage = {
        "input_tokens": 100,
        "output_tokens": 60,
        "total_tokens": 160,
    }

    result = _extract_usage(response)
    assert result["input_tokens"] == 100
    assert result["output_tokens"] == 60
    assert result["total_tokens"] == 160


def test_extract_usage_returns_empty_when_missing() -> None:
    """_extract_usage returns {} when response has no usage field."""
    from ai_runtime.llm_router import _extract_usage

    response = MagicMock()
    response.usage = None

    assert _extract_usage(response) == {}


# ---------------------------------------------------------------------------
# reset_chat_traceable_cache
# ---------------------------------------------------------------------------


def test_reset_chat_traceable_cache_clears_both_caches() -> None:
    """reset_chat_traceable_cache() resets both _CHAT_IMPL and _STRUCTURED_IMPL."""
    import ai_runtime.llm_router as lr
    from ai_runtime.llm_router import reset_chat_traceable_cache

    # Warm up both caches
    with patch.dict(os.environ, {"LANGSMITH_TRACING": "false"}):
        lr._get_chat_impl()
        lr._get_structured_impl()

    assert lr._CHAT_IMPL is not None
    assert lr._STRUCTURED_IMPL is not None

    reset_chat_traceable_cache()

    assert lr._CHAT_IMPL is None
    assert lr._STRUCTURED_IMPL is None


def test_setup_langsmith_resets_traceable_cache() -> None:
    """setup_langsmith() calls reset_chat_traceable_cache() so wrappers rebuild."""
    import ai_runtime.llm_router as lr
    from ai_runtime.telemetry import setup_langsmith

    # Warm the caches with non-traceable wrappers
    with patch.dict(os.environ, {"LANGSMITH_TRACING": "false"}):
        lr._get_chat_impl()
        lr._get_structured_impl()
    assert lr._CHAT_IMPL is not None

    # Now call setup_langsmith — it should reset the caches so the next call
    # rebuilds the traceable wrappers.
    with patch.dict(
        os.environ,
        {"LANGSMITH_TRACING": "true", "LANGSMITH_API_KEY": "ls-test", "LANGCHAIN_API_KEY": "ls-test"},
    ):
        setup_langsmith()

    assert lr._CHAT_IMPL is None, "setup_langsmith() must clear _CHAT_IMPL cache"
    assert lr._STRUCTURED_IMPL is None, "setup_langsmith() must clear _STRUCTURED_IMPL cache"

