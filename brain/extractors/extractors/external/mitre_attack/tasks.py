"""Celery wrapper for MITRE ATT&CK poll."""

from __future__ import annotations

from extractors._framework.celery_app import celery_app
from extractors.external._common import run_celery_async
from extractors.external.mitre_attack.extractor import MITREATTACKExtractor


@celery_app.task(name="extractors.external.mitre_attack.tasks.poll", queue="polling")
def poll() -> int:
    return run_celery_async(MITREATTACKExtractor)
