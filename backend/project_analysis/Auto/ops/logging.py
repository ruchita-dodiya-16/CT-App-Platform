"""Structured logging helpers for AutoFix operations.

Uses the platform's ``structlog`` when available; gracefully falls back
to the stdlib ``logging`` module.
"""

from __future__ import annotations

import logging
from typing import Any

from project_analysis.Auto.ops.redaction import redact_mapping, redact_secrets


def get_autofix_logger(name: str) -> Any:
    """Return a structured logger for *name*, falling back to stdlib."""
    try:
        import structlog

        return structlog.get_logger(name)
    except ImportError:
        return logging.getLogger(name)


def log_event(
    logger: Any,
    *,
    operation: str,
    stage: str,
    status: str,
    project_id: int | None = None,
    finding_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Emit a structured event through *logger* with safe, redacted fields."""
    payload: dict[str, Any] = {
        "autofix_operation": operation,
        "stage": stage,
        "status": status,
    }
    if project_id is not None:
        payload["project_id"] = project_id
    if finding_id is not None:
        payload["finding_id"] = finding_id
    if extra:
        payload.update(redact_mapping(extra))

    _emit(logger, "info", "autofix.event", payload)


def log_error(
    logger: Any,
    *,
    operation: str,
    error: BaseException | str,
    stage: str = "",
    project_id: int | None = None,
    finding_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Emit a structured error through *logger* with redaction."""
    err_str = redact_secrets(str(error)[:2000])
    payload: dict[str, Any] = {
        "autofix_operation": operation,
        "error": err_str,
    }
    if stage:
        payload["stage"] = stage
    if project_id is not None:
        payload["project_id"] = project_id
    if finding_id is not None:
        payload["finding_id"] = finding_id
    if extra:
        payload.update(redact_mapping(extra))

    _emit(logger, "error", "autofix.error", payload)


def redact_before_log(data: dict[str, Any]) -> dict[str, Any]:
    """Convenience wrapper: redact a dict before passing to a log call."""
    return redact_mapping(data)


def _emit(logger: Any, level: str, event_name: str, payload: dict[str, Any]) -> None:
    """Dispatch to structlog or stdlib logger."""
    try:
        fn = getattr(logger, level, None)
        if fn is None:
            fn = logger.info
        if hasattr(logger, "bind"):
            fn(event_name, **payload)
        else:
            fn("%s %s", event_name, payload)
    except Exception:
        pass
