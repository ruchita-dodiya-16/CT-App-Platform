"""Celery wrapper for OSV poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.osv.extractor import OSVExtractor


@celery_app.task(name="extractors.external.osv.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(OSVExtractor)
