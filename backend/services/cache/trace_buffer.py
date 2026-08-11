"""Redis-backed write buffer for AgentTrace ingestion.

Write path
----------
1. ``push_trace(data)``  — called by PolicyEngine immediately after building
   the trace dict.  Returns in < 1 ms; the HTTP response is sent right away.
2. ``flush_trace_buffer`` Celery task (every 10 s) — pops batches from the
   Redis list and bulk-inserts into the ``agent_traces`` Postgres table.

The buffer survives a Celery worker restart: Redis keeps the items until they
are popped.  If Redis is down the push is silently skipped and the trace falls
back to the existing synchronous DB path (non-fatal).

Key layout
----------
``traces:pending``               — Redis LIST; each item is a JSON object
``traces:dlq``                   — Dead-letter list for rows that failed DB
                                   insert after MAX_RETRIES attempts.
``traces:buffer_stats``          — Hash of counters (pushed, flushed, failed).
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List

_logger = logging.getLogger(__name__)

# Configurable via environment
BUFFER_KEY = os.getenv("TRACE_BUFFER_KEY", "traces:pending")
DLQ_KEY = os.getenv("TRACE_DLQ_KEY", "traces:dlq")
STATS_KEY = "traces:buffer_stats"
FLUSH_BATCH_SIZE = int(os.getenv("TRACE_FLUSH_BATCH_SIZE", "200"))
MAX_BUFFER_SIZE = int(os.getenv("TRACE_MAX_BUFFER_SIZE", "50000"))


def _get_redis():
    """Lazy import to avoid circular startup issues."""
    from core.redis_pool import get_redis

    return get_redis()


# ── Write helpers ────────────────────────────────────────────────────────────


def push_trace(data: Dict[str, Any]) -> bool:
    """Append a single trace dict to the Redis pending buffer.

    Returns True if successfully buffered, False if Redis is unavailable
    (caller should fall back to synchronous DB write).
    """
    try:
        r = _get_redis()
        current_size = r.llen(BUFFER_KEY)
        if current_size >= MAX_BUFFER_SIZE:
            _logger.warning(
                "trace_buffer: buffer full (%s items), dropping trace org=%s",
                current_size,
                data.get("org_id"),
            )
            r.hincrby(STATS_KEY, "dropped", 1)
            return False

        r.rpush(BUFFER_KEY, json.dumps(data, default=str))
        r.hincrby(STATS_KEY, "pushed", 1)
        return True
    except Exception as exc:
        _logger.warning("trace_buffer: push failed, falling back to sync: %s", exc)
        return False


def pop_traces(max_count: int = FLUSH_BATCH_SIZE) -> List[Dict[str, Any]]:
    """Pop up to *max_count* trace dicts from the left of the buffer.

    Uses a Lua script for atomic batch-pop so multiple workers don't
    double-process the same items.
    """
    try:
        r = _get_redis()
        # Atomic batch LPOP (Redis >= 6.2 supports LPOP key count)
        raw_items = r.lpop(BUFFER_KEY, max_count)
        if not raw_items:
            return []
        return [json.loads(item) for item in raw_items]
    except Exception as exc:
        _logger.error("trace_buffer: pop failed: %s", exc)
        return []


def move_to_dlq(items: List[Dict[str, Any]]) -> None:
    """Move failed items to the dead-letter queue for inspection."""
    try:
        r = _get_redis()
        pipe = r.pipeline()
        for item in items:
            pipe.rpush(DLQ_KEY, json.dumps(item, default=str))
        pipe.execute()
        r.hincrby(STATS_KEY, "dlq", len(items))
    except Exception as exc:
        _logger.error("trace_buffer: dlq write failed: %s", exc)


def pending_count() -> int:
    """Return number of traces waiting to be flushed."""
    try:
        return _get_redis().llen(BUFFER_KEY)
    except Exception:
        return -1


def buffer_stats() -> Dict[str, int]:
    """Return push/flush/dropped counters (for observability)."""
    try:
        r = _get_redis()
        raw = r.hgetall(STATS_KEY)
        return {k: int(v) for k, v in (raw or {}).items()}
    except Exception:
        return {}


# ── Read helpers (for Celery flush task) ────────────────────────────────────


def drain_to_db(db, batch_size: int = FLUSH_BATCH_SIZE) -> int:
    """Pop a batch from the buffer and bulk-insert into Postgres.

    Returns the number of rows inserted.  Must be called inside a Celery task
    that already holds a ``db`` SQLAlchemy session.
    """
    items = pop_traces(batch_size)
    if not items:
        return 0

    from services.cache._trace_persist import persist_batch

    failed = persist_batch(db, items)
    if failed:
        move_to_dlq(failed)
        _logger.warning("trace_buffer: %s/%s items moved to DLQ", len(failed), len(items))

    flushed = len(items) - len(failed)
    try:
        _get_redis().hincrby(STATS_KEY, "flushed", flushed)
    except Exception:
        pass

    return flushed
