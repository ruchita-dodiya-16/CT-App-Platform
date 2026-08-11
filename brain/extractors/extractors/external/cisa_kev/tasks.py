"""Celery wrapper for CISA KEV poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.cisa_kev.extractor import CISAKEVExtractor


@celery_app.task(name="extractors.external.cisa_kev.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(CISAKEVExtractor)
