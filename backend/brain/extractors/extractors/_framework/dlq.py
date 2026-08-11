"""Dead-letter queue helper."""

from __future__ import annotations

from typing import Any

from extractors._framework.config import get_settings
from extractors._framework.metrics import EXTRACTOR_DLQ
from extractors._framework.producer import producer


async def dlq_emit(
    *, extractor: str, reason: str, raw: Any, error: str | None = None
) -> None:
    settings = get_settings()
    payload = {
        "extractor": extractor,
        "reason": reason,
        "error": error,
        "raw": raw,
    }
    await producer.emit(topic=settings.BRAIN_DLQ_TOPIC, key=extractor, payload=payload)
    EXTRACTOR_DLQ.labels(extractor=extractor, reason=reason).inc()
