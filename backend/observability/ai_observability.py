"""
AI Workflow observability — replaces TaskResourceProfiler.

Provides ``AIWorkflowTracker`` context manager and ``@track_ai_workflow`` decorator.
Lightweight: no background threads, no psutil. Uses OTEL spans for timing.
Reports to structured logs, PostHog, and Sentry (on error).
"""

from __future__ import annotations

import logging
import time
import uuid
from functools import wraps
from typing import Any, Callable

from observability.context import get_context_dict, set_context
from observability.posthog import track_event

logger = logging.getLogger(__name__)


class AIWorkflowTracker:
    """
    Context manager that tracks an AI agent workflow execution.

    Usage::

        with AIWorkflowTracker("caa", job_id="123") as tracker:
            result = run_agent(...)
            tracker.record_tokens(input=1000, output=500)
    """

    def __init__(
        self,
        agent_name: str,
        *,
        job_id: str | None = None,
        model: str | None = None,
        metadata: dict[str, Any] | None = None,
    ):
        self.agent_name = agent_name
        self.job_id = job_id
        self.model = model
        self.metadata = metadata or {}
        self.workflow_id = str(uuid.uuid4())
        self.input_tokens: int = 0
        self.output_tokens: int = 0
        self.total_cost_usd: float = 0.0
        self.status: str = "started"
        self._start_time: float = 0.0
        self._span = None

    def __enter__(self) -> AIWorkflowTracker:
        self._start_time = time.perf_counter()
        set_context(workflow_id=self.workflow_id)

        tracer = _get_tracer()
        if tracer:
            ctx = get_context_dict()
            self._span = tracer.start_span(
                f"ai.workflow.{self.agent_name}",
                attributes={
                    "ai.agent_name": self.agent_name,
                    "ai.workflow_id": self.workflow_id,
                    "ai.job_id": self.job_id or "",
                    "ai.model": self.model or "",
                    "ct.request_id": ctx.get("request_id") or "",
                    "ct.user_id": ctx.get("user_id") or "",
                    "ct.user_email": ctx.get("user_email") or "",
                    "ct.session_id": ctx.get("session_id") or "",
                    "ct.org_id": ctx.get("org_id") or "",
                },
            )

        track_event(
            "agent.started",
            {
                "agent_name": self.agent_name,
                "job_id": self.job_id,
                "workflow_id": self.workflow_id,
            },
        )

        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:
        elapsed_ms = (time.perf_counter() - self._start_time) * 1000
        self.status = "failed" if exc_val is not None else "completed"

        if self._span:
            self._span.set_attribute("ai.status", self.status)
            self._span.set_attribute("ai.latency_ms", round(elapsed_ms, 2))
            self._span.set_attribute("ai.input_tokens", self.input_tokens)
            self._span.set_attribute("ai.output_tokens", self.output_tokens)
            self._span.set_attribute("ai.total_cost_usd", self.total_cost_usd)
            self._span.end()

        log_data = {
            "agent_name": self.agent_name,
            "workflow_id": self.workflow_id,
            "job_id": self.job_id,
            "status": self.status,
            "latency_ms": round(elapsed_ms, 2),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_cost_usd": self.total_cost_usd,
            "model": self.model,
            **self.metadata,
        }
        logger.info("ai_workflow_completed", extra=log_data)

        track_event(
            f"agent.{self.status}",
            {
                **log_data,
                **get_context_dict(),
            },
        )

        # Don't suppress the exception
        return False

    def record_tokens(
        self,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        """Accumulate token/cost metrics during the workflow."""
        self.input_tokens += input_tokens
        self.output_tokens += output_tokens
        self.total_cost_usd += cost_usd


def _get_tracer():
    """Lazy import to avoid circular dependencies."""
    try:
        from observability.tracing import get_tracer

        return get_tracer()
    except ImportError:
        return None


def track_ai_workflow(
    agent_name: str,
    *,
    model: str | None = None,
) -> Callable:
    """
    Decorator variant of AIWorkflowTracker.

    Usage::

        @track_ai_workflow("pea")
        def run_pea_analysis(job_id, params):
            ...
    """

    def decorator(func: Callable) -> Callable:
        @wraps(func)
        def wrapper(*args, **kwargs):
            job_id = kwargs.get("job_id") or (str(args[0]) if args else None)
            with AIWorkflowTracker(agent_name, job_id=job_id, model=model):
                return func(*args, **kwargs)

        return wrapper

    return decorator
