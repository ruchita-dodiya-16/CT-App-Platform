"""Optional OpenTelemetry spans per AutoFix stage."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

logger = logging.getLogger(__name__)

_STAGE_SPAN_NAMES: dict[str, str] = {
    "classify": "autofix.classify",
    "patch": "autofix.patch",
    "validate": "autofix.validate",
    "tier": "autofix.tier",
    "apply": "autofix.apply",
    "watchdog": "autofix.watchdog",
}


def _span_name(stage: str) -> str:
    return _STAGE_SPAN_NAMES.get(stage, f"autofix.{stage}")


@contextmanager
def traced_stage_sync(stage: str) -> Iterator[None]:
    """Sync context manager; no-op when tracer unavailable."""
    try:
        from observability.tracing import get_tracer

        tracer = get_tracer()
    except Exception:
        tracer = None
    if tracer is None:
        yield
        return
    name = _span_name(stage)
    try:
        with tracer.start_as_current_span(name):
            yield
    except Exception as exc:
        logger.debug("OTel span skipped for %s: %s", name, exc)
        yield


@asynccontextmanager
async def traced_stage(stage: str) -> AsyncIterator[None]:
    """Async context manager for stage spans."""
    try:
        from observability.tracing import get_tracer

        tracer = get_tracer()
    except Exception:
        tracer = None
    if tracer is None:
        yield
        return
    name = _span_name(stage)
    try:
        with tracer.start_as_current_span(name):
            yield
    except Exception as exc:
        logger.debug("OTel async span skipped for %s: %s", name, exc)
        yield
