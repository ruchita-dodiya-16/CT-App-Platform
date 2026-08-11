"""Celery app used by polling + generic extractors.

Webhook-style extractors (`WebhookExtractor.consume_loop`) run in the separate
`brain-extractor-stream` container (`python -m extractors._framework.stream_runner`).
This Celery app only schedules polling / generic tasks.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from extractors._framework.config import get_settings

_settings = get_settings()

celery_app = Celery(
    "brain_extractors",
    broker=_settings.BROKER_URL,
    backend=_settings.RESULT_BACKEND,
    include=[
        "extractors.external.osv.tasks",
        "extractors.external.nvd.tasks",
        "extractors.external.ghsa.tasks",
        "extractors.external.epss.tasks",
        "extractors.external.cisa_kev.tasks",
        "extractors.external.owasp.tasks",
        "extractors.external.nist_cis.tasks",
        "extractors.external.mitre_attack.tasks",
        "extractors.external.mitre_cwe.tasks",
        "extractors.external.mitre_capec.tasks",
        "extractors.external.mitre_atlas.tasks",
        "extractors.external.mitre_d3fend.tasks",
        "extractors.generic.tasks",
    ],
)

celery_app.conf.update(
    task_default_queue="polling",
    task_routes={
        "extractors.generic.*": {"queue": "generic"},
        "extractors.external.*": {"queue": "polling"},
    },
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=2,
    timezone="UTC",
    enable_utc=True,
)

# Schedule (V1 §2.5.1 cadences).
celery_app.conf.beat_schedule = {
    "osv-hourly": {"task": "extractors.external.osv.tasks.poll", "schedule": 3600.0},
    "nvd-hourly": {"task": "extractors.external.nvd.tasks.poll", "schedule": 3600.0},
    "ghsa-hourly": {"task": "extractors.external.ghsa.tasks.poll", "schedule": 3600.0},
    "epss-daily": {"task": "extractors.external.epss.tasks.poll", "schedule": 86400.0},
    "cisa-kev-daily": {
        "task": "extractors.external.cisa_kev.tasks.poll",
        "schedule": 86400.0,
    },
    "owasp-weekly": {
        "task": "extractors.external.owasp.tasks.poll",
        "schedule": crontab(minute=0, hour=2, day_of_week=1),
    },
    "nist-cis-quarterly": {
        "task": "extractors.external.nist_cis.tasks.poll",
        "schedule": crontab(minute=0, hour=3, day_of_month=1, month_of_year="1,4,7,10"),
    },
    "mitre-attack-weekly": {
        "task": "extractors.external.mitre_attack.tasks.poll",
        "schedule": crontab(minute=15, hour=2, day_of_week=1),
    },
    "mitre-cwe-weekly": {
        "task": "extractors.external.mitre_cwe.tasks.poll",
        "schedule": crontab(minute=30, hour=2, day_of_week=1),
    },
    "mitre-capec-weekly": {
        "task": "extractors.external.mitre_capec.tasks.poll",
        "schedule": crontab(minute=45, hour=2, day_of_week=1),
    },
    "mitre-atlas-weekly": {
        "task": "extractors.external.mitre_atlas.tasks.poll",
        "schedule": crontab(minute=0, hour=3, day_of_week=1),
    },
    "mitre-d3fend-weekly": {
        "task": "extractors.external.mitre_d3fend.tasks.poll",
        "schedule": crontab(minute=15, hour=3, day_of_week=1),
    },
    "generic-poll": {
        "task": "extractors.generic.tasks.poll_all",
        "schedule": 600.0,  # every 10 min
    },
}
