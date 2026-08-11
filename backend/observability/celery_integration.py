"""
Celery integration for observability context propagation.

Signal handlers:
- ``before_task_publish``: serializes context dict + W3C traceparent headers
- ``task_prerun``: restores context from headers into contextvars
- ``task_postrun`` / ``task_failure``: captures metrics, errors
- ``worker_process_init``: calls ``setup_observability("celery-worker")``
  per-fork-child (fixed from ``worker_init`` which ran in the parent process)
"""

from __future__ import annotations

import logging

from celery import Celery
from celery.signals import (
    before_task_publish,
    task_failure,
    task_postrun,
    task_prerun,
    worker_process_init,
)

from observability.context import restore_context, serialize_context

logger = logging.getLogger(__name__)

CONTEXT_HEADER_KEY = "ct_observability_context"


def setup_celery_observability(app: Celery) -> None:
    """
    Register all observability signal handlers on the given Celery app.
    Call after Celery app configuration in celery_app.py.
    """
    logger.info("Celery observability signals registered")


@before_task_publish.connect
def _inject_context_to_task(headers: dict | None = None, **kwargs) -> None:
    """
    Attach current observability context + W3C traceparent to task headers
    before publish so the worker child can restore them on execution.
    """
    if headers is None:
        return
    headers[CONTEXT_HEADER_KEY] = serialize_context()
    # Inject W3C traceparent/tracestate so the OTel CeleryInstrumentor can
    # link worker spans as children of the publishing span.
    try:
        from opentelemetry.propagate import inject

        inject(headers)
    except Exception:
        pass


@task_prerun.connect
def _restore_context_from_task(task=None, **kwargs) -> None:
    """Restore observability context from task headers at execution start."""
    if task is None:
        return
    request = task.request
    ctx = getattr(request, CONTEXT_HEADER_KEY, None)
    if ctx is None and hasattr(request, "headers"):
        ctx = (request.headers or {}).get(CONTEXT_HEADER_KEY)
    if ctx:
        restore_context(ctx)


@task_postrun.connect
def _on_task_postrun(task_id=None, task=None, retval=None, state=None, **kwargs) -> None:
    """Log task completion."""
    task_name = task.name if task else "unknown"
    logger.debug(
        "celery_task_completed",
        extra={
            "task_name": task_name,
            "task_id": task_id,
            "state": state,
        },
    )


@task_failure.connect
def _on_task_failure(task_id=None, exception=None, task=None, **kwargs) -> None:
    """Capture task failures to Sentry."""
    task_name = task.name if task else "unknown"
    logger.error(
        "celery_task_failed",
        extra={"task_name": task_name, "task_id": task_id},
    )
    if exception:
        try:
            from observability.sentry import capture_exception_with_context

            capture_exception_with_context(
                exception,
                extra={"task_name": task_name, "task_id": task_id},
            )
        except Exception:
            pass


@worker_process_init.connect
def _on_worker_process_init(**kwargs) -> None:
    """
    Initialize observability subsystems when a Celery *worker child process*
    starts (prefork pool).  Using ``worker_process_init`` instead of the old
    ``worker_init`` prevents spans from leaking across fork children and
    ensures each child has its own exporter connection.
    """
    try:
        from observability import setup_observability

        setup_observability("celery-worker")
    except Exception as exc:
        logger.warning("Failed to initialize observability in Celery worker: %s", exc)
