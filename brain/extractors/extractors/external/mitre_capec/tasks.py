"""Celery wrapper for CAPEC poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.mitre_capec.extractor import MITRECAPECExtractor


@celery_app.task(name="extractors.external.mitre_capec.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(MITRECAPECExtractor)
