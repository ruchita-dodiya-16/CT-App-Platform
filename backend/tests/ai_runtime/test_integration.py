"""
Integration tests for ai_runtime contract preservation and resilience.

These tests verify that:
- Audit logging never interrupts LLM call execution
- LangSmith disabled/unavailable does not affect execution
- llm_router correctly routes all request types
- Startup validation runs non-fatally on invalid/missing profiles
- AI_LLM_ROUTER_ENABLED flag is not checked in any runtime code path
- SCA _common.resolve_model_id() returns an alias, not a raw provider model
"""

from __future__ import annotations

import os
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from ai_runtime.schemas import LLMCallMetadata, LLMChatResponse


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _litellm_resp(content: str = "ok", model: str = "anthropic/claude-haiku-4-5") -> MagicMock:
    choice = MagicMock()
    choice.message.content = content
    choice.message.tool_calls = None
    choice.finish_reason = "stop"
    usage = MagicMock()
    usage.prompt_tokens = 5
    usage.completion_tokens = 3
    usage.total_tokens = 8
    resp = MagicMock()
    resp.choices = [choice]
    resp.model = model
    resp.usage = usage
    resp.id = "integ-test-id"
    resp._hidden_params = {}
    return resp


def _meta(**kwargs: Any) -> LLMCallMetadata:
    return LLMCallMetadata(
        feature_name=kwargs.get("feature_name", "integration_test"),
        agent_key=kwargs.get("agent_key", "test"),
        pipeline_stage="test",
        purpose="integration testing",
    )


# ---------------------------------------------------------------------------
# Resilience: audit DB failure must not interrupt LLM call
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_audit_db_failure_does_not_interrupt_chat() -> None:
    """A DB write error in write_audit_record_async must never propagate to the caller."""
    from ai_runtime import llm_router

    mock_resp = _litellm_resp("The answer is 42")

    async def db_explodes(record: Any) -> None:
        raise Exception("DB connection lost")

    with (
        patch("litellm.acompletion", new_callable=AsyncMock, return_value=mock_resp),
        patch("ai_runtime.audit.write_audit_record_async", side_effect=db_explodes),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        response = await llm_router.chat(
            alias="agent_fast",
            messages=[{"role": "user", "content": "What is 6 * 7?"}],
            metadata=_meta(),
        )

    # LLM call must succeed despite audit write failure
    assert isinstance(response, LLMChatResponse)
    assert response.content == "The answer is 42"


@pytest.mark.asyncio
async def test_audit_db_failure_does_not_interrupt_structured() -> None:
    """DB write failure in structured() must not propagate."""
    from ai_runtime import llm_router

    mock_resp = _litellm_resp('{"result": "ok"}')

    async def db_explodes(record: Any) -> None:
        raise Exception("DB timeout")

    with (
        patch("litellm.acompletion", new_callable=AsyncMock, return_value=mock_resp),
        patch("ai_runtime.audit.write_audit_record_async", side_effect=db_explodes),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        response = await llm_router.structured(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Return JSON"}],
            metadata=_meta(),
        )

    assert isinstance(response, LLMChatResponse)
    assert "result" in response.content


# ---------------------------------------------------------------------------
# LangSmith disabled — execution must not be affected
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_langsmith_unavailable_does_not_affect_chat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When LANGSMITH is not configured, get_langsmith_run_id() returns None safely."""
    from ai_runtime import llm_router

    monkeypatch.delenv("LANGCHAIN_API_KEY", raising=False)
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)

    mock_resp = _litellm_resp("Hello from test")

    with (
        patch("litellm.acompletion", new_callable=AsyncMock, return_value=mock_resp),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
    ):
        response = await llm_router.chat(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Hi"}],
            metadata=_meta(),
        )

    assert isinstance(response, LLMChatResponse)
    assert response.content == "Hello from test"


# ---------------------------------------------------------------------------
# AI_LLM_ROUTER_ENABLED flag is not checked in runtime code
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_llm_router_ignores_ai_llm_router_enabled_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Setting AI_LLM_ROUTER_ENABLED=false does not disable the router."""
    from ai_runtime import llm_router

    monkeypatch.setenv("AI_LLM_ROUTER_ENABLED", "false")
    mock_resp = _litellm_resp("Still works")

    with (
        patch("litellm.acompletion", new_callable=AsyncMock, return_value=mock_resp),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        response = await llm_router.chat(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Hi"}],
            metadata=_meta(),
        )

    # Router must work regardless of the flag
    assert isinstance(response, LLMChatResponse)
    assert response.content == "Still works"


# ---------------------------------------------------------------------------
# llm_router routes all request types
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_llm_router_routes_chat_and_structured() -> None:
    """chat() and structured() both route through LiteLLM acompletion."""
    from ai_runtime import llm_router

    call_count = 0

    async def fake_completion(**kwargs: Any) -> Any:
        nonlocal call_count
        call_count += 1
        return _litellm_resp('{"x": 1}')

    with (
        patch("litellm.acompletion", side_effect=fake_completion),
        patch("ai_runtime.audit.write_audit_record_async", new_callable=AsyncMock),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
    ):
        await llm_router.chat(
            alias="agent_fast",
            messages=[{"role": "user", "content": "Hi"}],
            metadata=_meta(),
        )
        await llm_router.structured(
            alias="agent_fast",
            messages=[{"role": "user", "content": "JSON"}],
            metadata=_meta(),
        )

    assert call_count == 2


# ---------------------------------------------------------------------------
# Audit error path: failure audit written on LiteLLM exception
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failure_audit_written_on_llm_exception() -> None:
    """When LiteLLM raises, a failure audit record must be written with status=failure."""
    from ai_runtime import llm_router
    from ai_runtime.schemas import AuditStatus

    recorded: list[Any] = []

    async def capture_audit(record: Any) -> None:
        recorded.append(record)

    async def explode(**kwargs: Any) -> Any:
        raise Exception("Model is overloaded")

    with (
        patch("litellm.acompletion", side_effect=explode),
        patch("ai_runtime.audit.write_audit_record_async", side_effect=capture_audit),
        patch("ai_runtime.telemetry.get_langsmith_run_id", return_value=None),
        patch("asyncio.sleep", new_callable=AsyncMock),
    ):
        with pytest.raises(Exception):
            await llm_router.chat(
                alias="agent_fast",
                messages=[{"role": "user", "content": "Hi"}],
                metadata=_meta(),
            )

    assert len(recorded) >= 1
    assert recorded[-1].status in (AuditStatus.failure.value, AuditStatus.timeout.value)
    assert recorded[-1].error_type is not None


# ---------------------------------------------------------------------------
# SCA model alias: no hardcoded provider model names
# ---------------------------------------------------------------------------


def test_sca_resolve_model_id_returns_alias_not_provider_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """resolve_model_id() must return a provider-agnostic alias by default."""
    from ai_engine.sca_intelligence.agents._common import resolve_model_id

    monkeypatch.delenv("SCA_AI_SDK_MODEL", raising=False)
    alias = resolve_model_id(None)
    # Must be an alias, never a raw provider model (those contain '/')
    assert "/" not in alias, f"Expected model alias but got provider model: {alias!r}"
    assert alias  # non-empty


def test_sca_resolve_model_id_respects_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SCA_AI_SDK_MODEL env var overrides the default alias."""
    from ai_engine.sca_intelligence.agents._common import resolve_model_id

    monkeypatch.setenv("SCA_AI_SDK_MODEL", "custom_alias")
    assert resolve_model_id(None) == "custom_alias"


# ---------------------------------------------------------------------------
# Startup validation — non-fatal on profile issues
# ---------------------------------------------------------------------------


def test_validate_at_startup_is_non_fatal_with_missing_profile() -> None:
    """validate_at_startup() should not raise for a misconfigured deployment."""
    from ai_runtime.config import validate_at_startup

    # Should not raise — startup validation is advisory
    try:
        validate_at_startup()
    except Exception as exc:
        # If it raises, it must be a documented, catchable exception
        assert exc is not None  # it raised, that's the assertion failure path
        pytest.fail(f"validate_at_startup() raised unexpectedly: {exc}")


# ---------------------------------------------------------------------------
# Profile resolution: _DEFAULT_PROFILE_ID is "default"
# ---------------------------------------------------------------------------


def test_default_profile_id_is_default() -> None:
    """_DEFAULT_PROFILE_ID must be 'default', not 'local_dev'."""
    from ai_runtime.config import _DEFAULT_PROFILE_ID

    assert _DEFAULT_PROFILE_ID == "default", (
        f"_DEFAULT_PROFILE_ID must be 'default' to match llm_profiles.yaml header, "
        f"got: {_DEFAULT_PROFILE_ID!r}"
    )


def test_ai_llm_router_enabled_defaults_to_true(monkeypatch: pytest.MonkeyPatch) -> None:
    """AI_LLM_ROUTER_ENABLED default must be true after migration."""
    monkeypatch.delenv("AI_LLM_ROUTER_ENABLED", raising=False)
    from importlib import reload

    import core.config as core_config_module
    cfg = core_config_module.Settings()  # type: ignore[attr-defined]
    # Default should be true
    assert cfg.AI_LLM_ROUTER_ENABLED is True
