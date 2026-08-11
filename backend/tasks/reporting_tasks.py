"""
Reporting Celery tasks — daily digest generation and delivery.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, timedelta
from typing import Optional

from celery_app import celery

logger = logging.getLogger(__name__)


@celery.task(
    name="tasks.reporting_tasks.daily_digest",
    queue="low_priority",
    max_retries=2,
    default_retry_delay=300,
    soft_time_limit=300,
    time_limit=360,
)
def daily_digest(report_date_iso: Optional[str] = None) -> dict:
    """Generate and send the daily digest for *report_date_iso* (YYYY-MM-DD).

    Defaults to yesterday UTC when not supplied. Returns a summary dict
    suitable for the Celery result backend.
    """
    from reporting.daily_digest import run_daily_digest

    if report_date_iso:
        report_date = date.fromisoformat(report_date_iso)
    else:
        report_date = date.today() - timedelta(days=1)

    logger.info("daily_digest task: running for %s", report_date)

    try:
        payload = asyncio.get_event_loop().run_until_complete(run_daily_digest(report_date))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        payload = loop.run_until_complete(run_daily_digest(report_date))

    return {
        "report_date": str(payload.report_date),
        "total_errors": payload.sentry.total_errors,
        "unique_users": payload.posthog.unique_users,
        "new_users": payload.db.new_users,
        "correlations": len(payload.correlations),
    }
