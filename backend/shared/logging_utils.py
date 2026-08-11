"""Structured-log formatter and context builder."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any


class StructuredFormatter(logging.Formatter):
    """Format log records as single-line JSON for machine consumption."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info and record.exc_info[1]:
            payload["exception"] = str(record.exc_info[1])
        extra = getattr(record, "_extra", None)
        if extra and isinstance(extra, dict):
            payload.update(extra)
        return json.dumps(payload, default=str)


def get_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    """Return a logger configured with :class:`StructuredFormatter`."""
    log = logging.getLogger(name)
    if not log.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredFormatter())
        log.addHandler(handler)
    log.setLevel(level)
    return log


def log_context(**kwargs: Any) -> dict[str, Any]:
    """Build a context dict suitable for structured-log extras."""
    return {k: v for k, v in kwargs.items() if v is not None}
