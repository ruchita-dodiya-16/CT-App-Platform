"""Celery app for batch linkers (ownership, similarity, materialized views)."""

from __future__ import annotations

import asyncio

from celery import Celery
from celery.schedules import crontab

from linkers.config import get_settings
from linkers.materialized_view_builder import refresh_views
from linkers.ownership_linker import run_ownership

_settings = get_settings()

celery_app = Celery(
    "brain_linkers",
    broker=_settings.BROKER_URL,
    backend=_settings.RESULT_BACKEND,
)
celery_app.conf.update(
    task_default_queue="linkers",
    task_acks_late=True,
    timezone="UTC",
    enable_utc=True,
)


@celery_app.task(name="brain.linkers.refresh_materialized_views")
def task_refresh_materialized_views() -> int:
    return asyncio.run(refresh_views())


@celery_app.task(name="brain.linkers.run_ownership")
def task_run_ownership() -> int:
    return asyncio.run(run_ownership())


celery_app.conf.beat_schedule = {
    "refresh-materialized-views-nightly": {
        "task": "brain.linkers.refresh_materialized_views",
        "schedule": crontab(minute=15, hour=3),
    },
    "ownership-nightly": {
        "task": "brain.linkers.run_ownership",
        "schedule": crontab(minute=45, hour=3),
    },
}
