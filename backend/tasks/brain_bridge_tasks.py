"""Celery tasks for backend-to-brain delivery."""

import logging

from celery_app import celery
from database.db import get_db_session
from services.brain_bridge.service import (
    cleanup_delivered_events,
    dispatch_outbox_entry,
    get_due_outbox_ids,
)

logger = logging.getLogger(__name__)


@celery.task(name="tasks.brain_bridge_tasks.enqueue_brain_outbox_dispatch_batch")
def enqueue_brain_outbox_dispatch_batch(outbox_ids: list[int]) -> dict:
    """Enqueue one delivery task per outbox id."""
    for outbox_id in outbox_ids:
        dispatch_brain_outbox_entry.delay(outbox_id)
    logger.info("brain_bridge_enqueue_batch queued=%s", len(outbox_ids))
    return {"queued": len(outbox_ids), "outbox_ids": outbox_ids}


@celery.task(name="tasks.brain_bridge_tasks.schedule_brain_outbox_dispatch")
def schedule_brain_outbox_dispatch() -> dict:
    """Scan due outbox entries and fan them out to delivery tasks."""
    with get_db_session() as session:
        outbox_ids = get_due_outbox_ids(session)

    return enqueue_brain_outbox_dispatch_batch(outbox_ids)


@celery.task(name="tasks.brain_bridge_tasks.dispatch_brain_outbox_entry")
def dispatch_brain_outbox_entry(outbox_id: int) -> dict:
    """Deliver one outbox entry to Brain."""
    return dispatch_outbox_entry(outbox_id)


@celery.task(name="tasks.brain_bridge_tasks.cleanup_brain_outbox_retention")
def cleanup_brain_outbox_retention() -> dict:
    """Purge delivered/dead-lettered outbox rows past retention windows."""
    with get_db_session() as session:
        return cleanup_delivered_events(session)
