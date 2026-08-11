"""Celery wrapper for GHSA poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.ghsa.extractor import GHSAExtractor


@celery_app.task(name="extractors.external.ghsa.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(GHSAExtractor)
