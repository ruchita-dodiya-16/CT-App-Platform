"""Celery wrapper for NIST/CIS poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.nist_cis.extractor import NISTCISExtractor


@celery_app.task(name="extractors.external.nist_cis.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(NISTCISExtractor)
