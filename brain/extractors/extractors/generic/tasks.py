"""Celery task: poll all generic connectors every 10 minutes."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.generic.polling_handler import poll_all_sync


@celery_app.task(name="extractors.generic.tasks.poll_all", queue="generic")
def poll_all() -> int:
    return poll_all_sync()
