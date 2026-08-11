"""
Sentry integration for error tracking.

Conditional initialization: only active when SENTRY_DSN is set.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from core.config import get_settings
from observability.context import get_context_dict

logger = logging.getLogger(__name__)

_initialized = False

# Regex patterns for fields to redact from Sentry event bodies.
_PII_PATTERNS = [
    re.compile(r"password", re.I),
    re.compile(r"secret", re.I),
    re.compile(r"token", re.I),
    re.compile(r"authorization", re.I),
    re.compile(r"credit.?card", re.I),
    re.compile(r"ssn", re.I),
]


def _redact_pii(event: dict, hint: dict) -> dict:  # noqa: ARG001
    """
    Scrub PII from Sentry events before they are sent when SENTRY_SEND_PII
    is False.  Only called when ``before_send`` is wired up.
    """
    settings = get_settings()
    if settings.SENTRY_SEND_PII:
        return event

    request = event.get("request") or {}
    data = request.get("data")
    if isinstance(data, dict):
        for key in list(data.keys()):
            if any(p.search(key) for p in _PII_PATTERNS):
                data[key] = "[Filtered]"

    headers = request.get("headers") or {}
    if isinstance(headers, dict):
        for key in list(headers.keys()):
            if any(p.search(key) for p in _PII_PATTERNS):
                headers[key] = "[Filtered]"

    return event


def setup_sentry(service_name: str) -> None:
    global _initialized
    if _initialized:
        return

    settings = get_settings()
    dsn = settings.SENTRY_DSN
    if not dsn:
        logger.info("SENTRY_DSN not set, Sentry error tracking disabled")
        return

    try:
        import sentry_sdk
        from sentry_sdk.integrations.celery import CeleryIntegration
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration

        integrations = [
            FastApiIntegration(transaction_style="endpoint"),
            CeleryIntegration(
                propagate_traces=True,
                monitor_beat_tasks=True,
            ),
            LoggingIntegration(
                level=logging.INFO,
                event_level=logging.ERROR,
            ),
        ]

        # Optional integrations — silently skipped if package not installed.
        _optional = [
            ("sentry_sdk.integrations.httpx", "HttpxIntegration"),
            ("sentry_sdk.integrations.sqlalchemy", "SqlalchemyIntegration"),
            ("sentry_sdk.integrations.anthropic", "AnthropicIntegration"),
            ("sentry_sdk.integrations.langchain", "LangchainIntegration"),
            ("sentry_sdk.integrations.openai", "OpenAIIntegration"),
            (
                "sentry_sdk.integrations.huggingface_hub",
                "HuggingfaceHubIntegration",
            ),
            ("sentry_sdk.integrations.cohere", "CohereIntegration"),
        ]
        for module_path, class_name in _optional:
            try:
                mod = __import__(module_path, fromlist=[class_name])
                cls = getattr(mod, class_name)
                integrations.append(cls())
                logger.debug("Sentry %s enabled", class_name)
            except Exception:
                pass

        sentry_sdk.init(
            dsn=dsn,
            environment=settings.SENTRY_ENVIRONMENT,
            traces_sample_rate=settings.SENTRY_TRACES_SAMPLE_RATE,
            profiles_sample_rate=settings.SENTRY_PROFILES_SAMPLE_RATE,
            send_default_pii=settings.SENTRY_SEND_PII,
            integrations=integrations,
            release=f"{service_name}@{settings.APP_VERSION}",
            server_name=service_name,
            before_send=_redact_pii,
            trace_propagation_targets=[
                "localhost",
                settings.API_PUBLIC_HOST,
            ],
        )
        _initialized = True
        logger.info("Sentry initialized for %s", service_name)
    except ImportError:
        logger.warning("sentry-sdk not installed, Sentry error tracking disabled")
    except Exception as exc:
        logger.warning("Failed to initialize Sentry: %s", exc)


def set_sentry_context() -> None:
    """Copy current observability context to the current Sentry scope."""
    try:
        import sentry_sdk
    except ImportError:
        return

    ctx = get_context_dict()
    scope = sentry_sdk.get_current_scope()
    for key, value in ctx.items():
        if value is not None:
            scope.set_tag(f"ct.{key}", value)

    user_data: dict[str, str] = {}
    if ctx.get("user_id"):
        user_data["id"] = ctx["user_id"]
    if ctx.get("user_email"):
        user_data["email"] = ctx["user_email"]
    if user_data:
        scope.set_user(user_data)


def capture_exception_with_context(
    exc: Exception,
    extra: dict[str, Any] | None = None,
) -> None:
    """Capture an exception to Sentry with current observability context."""
    try:
        import sentry_sdk
    except ImportError:
        return

    set_sentry_context()
    scope = sentry_sdk.get_isolation_scope()
    if extra:
        for key, value in extra.items():
            scope.set_extra(key, value)
    sentry_sdk.capture_exception(exc)
