"""
Observability package — unified setup for tracing, logging, Sentry, and PostHog.

Call ``setup_observability(service_name)`` once at application startup.
The function is idempotent (safe to call multiple times).

Thread/process safety: the ``_initialized`` guard is safe under Python's GIL and
fork-based multiprocessing (Gunicorn prefork, Celery prefork). Each process gets
its own copy of the module globals after ``os.fork()``.
"""

from __future__ import annotations

import atexit
import logging

_initialized = False


def setup_observability(service_name: str = "ct-backend") -> None:
    """
    Initialize all observability subsystems.

    Should be called once at app startup (FastAPI lifespan or Celery worker_init).
    Reads configuration from environment variables. Idempotent.
    """
    global _initialized
    if _initialized:
        return
    _initialized = True

    # 1. Structured logging (must be first so other subsystems log properly)
    from observability.structured_logging import setup_logging

    setup_logging()

    logger = logging.getLogger(__name__)
    logger.info("Initializing observability for %s", service_name)

    # 2. Tracing (OTEL / Logfire)
    from observability.tracing import setup_tracing

    setup_tracing(service_name)

    # 3. Sentry error tracking
    from observability.sentry import setup_sentry

    setup_sentry(service_name)

    # 4. PostHog product analytics
    from observability.posthog import setup_posthog

    setup_posthog()

    atexit.register(shutdown_observability)

    logger.info("Observability fully initialized for %s", service_name)


def shutdown_observability() -> None:
    """Flush buffered telemetry on process exit. Registered via ``atexit``."""
    from observability.posthog import shutdown_posthog

    shutdown_posthog()

    try:
        from opentelemetry import trace

        provider = trace.get_tracer_provider()
        if hasattr(provider, "force_flush"):
            provider.force_flush(timeout_millis=5000)
    except Exception:
        pass
