"""Celery wrapper for D3FEND poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.mitre_d3fend.extractor import MITRED3FENDExtractor


@celery_app.task(name="extractors.external.mitre_d3fend.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(MITRED3FENDExtractor)
