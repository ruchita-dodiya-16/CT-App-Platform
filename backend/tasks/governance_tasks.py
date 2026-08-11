"""
Celery tasks for governance trace persistence.

Drains a Redis write-through buffer and bulk-inserts into PostgreSQL.
"""

import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task(
    name="tasks.governance_tasks.flush_trace_buffer",
    bind=True,
    max_retries=3,
    default_retry_delay=5,
    acks_late=True,
    queue="high_priority",
)
def flush_trace_buffer(self, batch_size: int = 200):
    """
    Drain Redis trace buffer into PostgreSQL.

    Runs every 5s via Celery Beat. Currently a placeholder until the
    governance data manager is reimplemented against the new schema.
    """
    try:
        from core.redis_pool import get_redis

        r = get_redis()
        if not r:
            return {"flushed": 0, "reason": "redis_unavailable"}

        pending = r.llen("ct:governance:trace_buffer")
        if pending == 0:
            return {"flushed": 0}

        import json

        from database.db import get_db_session
        from database.models.governance_models import AgentTrace

        count = min(batch_size, pending)
        # Peek without consuming — LPOP before commit risks data loss
        items = r.lrange("ct:governance:trace_buffer", 0, count - 1)
        if not items:
            return {"flushed": 0}

        flushed = 0
        with get_db_session() as session:
            for raw in items:
                try:
                    data = json.loads(raw)
                    trace = AgentTrace(
                        org_id=data["org_id"],
                        user_id=data.get("user_id"),
                        event_type=data.get("event_type", "unknown"),
                        agent_name=data.get("agent_name"),
                        ide_source=data.get("ide_source"),
                        verdict=data.get("verdict", "allow"),
                        reason=data.get("reason"),
                        payload_summary=data.get("payload_summary"),
                        latency_ms=data.get("latency_ms"),
                    )
                    session.add(trace)
                    flushed += 1
                except (KeyError, ValueError) as e:
                    logger.warning("Skipped malformed trace: %s", e)
            # session commits here; only then remove from Redis
        # Trim consumed items after successful DB commit
        r.ltrim("ct:governance:trace_buffer", count, -1)

        if flushed:
            logger.info("Flushed %d governance traces to DB", flushed)

        remaining = r.llen("ct:governance:trace_buffer")
        if remaining > 0:
            flush_trace_buffer.apply_async(kwargs={"batch_size": batch_size}, countdown=1)

        return {"flushed": flushed, "pending": remaining}

    except Exception as exc:
        logger.error("Trace flush failed: %s", exc)
        raise self.retry(exc=exc)
