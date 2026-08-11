"""Celery app for the learning subsystem."""

from __future__ import annotations

import asyncio

from celery import Celery
from celery.schedules import crontab

from learning.active_learning.uncertainty_sampler import sample_uncertain
from learning.calibration.temperature_scaling import fit_calibration
from learning.config import get_settings
from learning.decay.false_positive_decay import apply_false_positive_decay
from learning.decay.stale_atom_decay import apply_stale_decay
from learning.finetune.reranker_finetune import trigger_finetune

_settings = get_settings()
celery_app = Celery(
    "brain_learning",
    broker=_settings.BROKER_URL,
    backend=_settings.RESULT_BACKEND,
)
celery_app.conf.update(
    task_default_queue="learning",
    task_acks_late=True,
    timezone="UTC",
    enable_utc=True,
)


@celery_app.task(name="brain.learning.calibration.fit")
def task_fit_calibration() -> int:
    return asyncio.run(fit_calibration())


@celery_app.task(name="brain.learning.decay.false_positive")
def task_false_positive_decay() -> int:
    return asyncio.run(apply_false_positive_decay())


@celery_app.task(name="brain.learning.decay.stale")
def task_stale_decay() -> int:
    return asyncio.run(apply_stale_decay())


@celery_app.task(name="brain.learning.active.sample")
def task_sample_uncertain() -> int:
    return asyncio.run(sample_uncertain())


@celery_app.task(name="brain.learning.finetune.trigger")
def task_trigger_finetune() -> str | None:
    return asyncio.run(trigger_finetune())


celery_app.conf.beat_schedule = {
    "calibration-weekly": {
        "task": "brain.learning.calibration.fit",
        "schedule": crontab(minute=0, hour=4, day_of_week=1),
    },
    "false-positive-decay-hourly": {
        "task": "brain.learning.decay.false_positive",
        "schedule": 3600.0,
    },
    "stale-decay-nightly": {
        "task": "brain.learning.decay.stale",
        "schedule": crontab(minute=0, hour=2),
    },
    "uncertainty-sampling-15min": {
        "task": "brain.learning.active.sample",
        "schedule": 900.0,
    },
    "reranker-finetune-monthly": {
        "task": "brain.learning.finetune.trigger",
        "schedule": crontab(minute=0, hour=5, day_of_month=1),
    },
}
