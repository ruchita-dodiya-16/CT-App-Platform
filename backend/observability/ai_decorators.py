"""
Native-OTEL decorator for AI agent entrypoints.

Provides ``@traced_agent`` — a lightweight async wrapper that:
- Creates an OTEL span named ``agent.<name>`` under the current trace context
- Propagates all ``ct.*`` identifiers from the context vars onto the span
- Generates / reuses ``workflow_id`` and stores it as ``ct.workflow.id``
- Captures token/cost/model attributes via the ``record_llm_usage`` helper
- Applies the ``AI_CAPTURE_CONTENT`` policy for prompt/response capture

Usage::

    from observability.ai_decorators import traced_agent, record_llm_usage

    @traced_agent("pr_orchestrator")
    async def run_orchestrator(*, workflow_id: str | None = None, **kw):
        response = await anthropic_client.messages.create(...)
        record_llm_usage(response)       # attaches llm.* attrs to current span
        return response

Vendor-specific auto-instrumentation (Anthropic, OpenAI, LangChain) is
intentionally deferred to the Logfire integration plan and will populate
``llm.*`` attributes automatically at that time.
"""

from __future__ import annotations

import hashlib
import uuid
from functools import wraps
from typing import Any

from opentelemetry import trace

from observability.context import get_context_dict, set_context

_tracer = trace.get_tracer("ct.ai")


def traced_agent(name: str):
    """
    Decorator factory that wraps an async agent entrypoint with an OTEL span.

    Parameters
    ----------
    name:
        Human-readable agent name used in the span name and ``ct.agent.name``
        attribute (e.g. ``"caa"``, ``"pr_orchestrator"``).
    """

    def decorator(fn):
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            workflow_id = kwargs.get("workflow_id") or str(uuid.uuid4())
            set_context(workflow_id=workflow_id)

            with _tracer.start_as_current_span(f"agent.{name}") as span:
                # Propagate all business context vars onto the span.
                for k, v in get_context_dict().items():
                    if v is not None:
                        span.set_attribute(f"ct.{k}", str(v))
                span.set_attribute("ct.agent.name", name)
                span.set_attribute("ct.workflow.id", workflow_id)

                try:
                    result = await fn(*args, **kwargs)
                    span.set_attribute("ct.agent.status", "ok")
                    return result
                except Exception as exc:
                    span.set_attribute("ct.agent.status", "error")
                    span.record_exception(exc)
                    raise

        return wrapper

    return decorator


def record_llm_usage(
    response: Any,
    *,
    prompt: str | None = None,
    response_text: str | None = None,
) -> None:
    """
    Attach ``llm.*`` attributes to the *current* OTEL span.

    Supports Anthropic ``Message`` objects and any object with a ``usage``
    attribute that has ``input_tokens`` / ``output_tokens`` fields.

    Prompt capture is controlled by the ``AI_CAPTURE_CONTENT`` env flag:
    - ``True``  → full prompt/response text (dev/staging only)
    - ``False`` → SHA-256 hash of prompt + token count (production default)
    """
    span = trace.get_current_span()
    if span is None or not span.is_recording():
        return

    try:
        from core.config import get_settings

        settings = get_settings()
    except Exception:
        return

    # Model attribute
    model = getattr(response, "model", None)
    if model:
        span.set_attribute("llm.model", str(model))

    # Token usage
    usage = getattr(response, "usage", None)
    if usage:
        input_tokens = getattr(usage, "input_tokens", None)
        output_tokens = getattr(usage, "output_tokens", None)
        if input_tokens is not None:
            span.set_attribute("llm.input_tokens", int(input_tokens))
        if output_tokens is not None:
            span.set_attribute("llm.output_tokens", int(output_tokens))

    # Prompt / response capture
    if prompt is not None:
        if settings.AI_CAPTURE_CONTENT:
            span.set_attribute("ai.prompt", prompt[:8000])
        else:
            digest = hashlib.sha256(prompt.encode("utf-8", errors="replace")).hexdigest()
            span.set_attribute("ai.prompt.sha256", digest)
            span.set_attribute("ai.prompt.tokens", len(prompt.split()))

    if response_text is not None and settings.AI_CAPTURE_CONTENT:
        span.set_attribute("ai.response", response_text[:8000])
