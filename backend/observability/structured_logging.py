"""
Structured logging using structlog.

Auto-injects request_id, user_id, workflow_id, org_id from contextvars.
Drop-in replacement: ``from observability.structured_logging import get_logger``.
Existing ``logging.getLogger(__name__)`` calls continue to work because
structlog is configured to intercept stdlib logging.
"""

from __future__ import annotations

import logging
import sys

import structlog

from core.config import get_settings
from observability.context import get_context_dict

_initialized = False


def _add_context(logger: logging.Logger, method_name: str, event_dict: dict) -> dict:
    """Processor that injects observability context into every log entry."""
    ctx = get_context_dict()
    for key, value in ctx.items():
        if value is not None:
            event_dict.setdefault(key, value)
    return event_dict


def setup_logging() -> None:
    global _initialized
    if _initialized:
        return
    _initialized = True

    settings = get_settings()
    log_format = settings.LOG_FORMAT
    log_level = settings.LOG_LEVEL

    shared_processors: list = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        _add_context,
    ]

    if log_format == "json":
        renderer = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer()

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        processor=renderer,
        foreign_pre_chain=shared_processors,
    )

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)

    root_logger = logging.getLogger()
    root_logger.handlers.clear()
    root_logger.addHandler(handler)
    root_logger.setLevel(getattr(logging, log_level, logging.INFO))

    # Quiet down noisy third-party loggers
    for noisy in ("uvicorn.access", "httpx", "httpcore", "celery.worker.strategy"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    # aiokafka emits ERROR-level logs when it cannot reach a Kafka broker
    # (e.g. [Errno -2] Name or service not known). These are expected when
    # the Kafka/Redpanda service is temporarily unavailable and should not
    # page Sentry (CT-DEV-7F / CT-DEV-7G). Cap at WARNING so the messages
    # still appear in local logs but are excluded from Sentry error capture.
    logging.getLogger("aiokafka").setLevel(logging.WARNING)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Get a structured logger. Context is auto-injected."""
    return structlog.get_logger(name)
