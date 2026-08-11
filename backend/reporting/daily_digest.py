"""
Daily digest orchestrator.

Fetches data from all available sources, correlates events across tools,
renders HTML + plain-text email templates, sends the digest, and persists
the artefact via the storage module.

Logfire section is live when OBSERVABILITY_BACKEND=logfire and
LOGFIRE_READ_TOKEN is set; falls back to a placeholder otherwise.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from core.config import get_settings
from reporting.correlator import (
    CorrelatedIssue,
    build_correlations,
)
from reporting.email import render_and_send
from reporting.sources.db_source import (
    DbMetrics,
    fetch_db_metrics,
)
from reporting.sources.logfire_source import (
    LogfireMetrics,
    fetch_logfire_metrics,
)
from reporting.sources.posthog_source import (
    PostHogMetrics,
    fetch_posthog_metrics,
)
from reporting.sources.sentry_source import (
    SentryMetrics,
    fetch_sentry_metrics,
)
from reporting.storage import persist_report

logger = logging.getLogger(__name__)


@dataclass
class DigestPayload:
    report_date: date
    sentry: SentryMetrics
    posthog: PostHogMetrics
    db: DbMetrics
    logfire: LogfireMetrics
    correlations: list[CorrelatedIssue] = field(default_factory=list)
    # Which deployment environment this digest covers (demo / production / …).
    # Populated from SENTRY_ENVIRONMENT and used in the email subject + templates.
    environment: str = "production"
    # The app hostname used to scope PostHog queries (e.g. app.cognitivtrust.com).
    app_host: str = ""


async def run_daily_digest(
    report_date: Optional[date] = None,
) -> DigestPayload:
    """Collect metrics, render, send and persist the daily digest.

    Args:
        report_date: Date to report on. Defaults to yesterday UTC.

    Returns:
        The fully-populated DigestPayload.
    """
    from urllib.parse import urlparse

    if report_date is None:
        report_date = date.today() - timedelta(days=1)

    settings = get_settings()
    environment = settings.SENTRY_ENVIRONMENT
    _parsed = urlparse(settings.FRONTEND_URL)
    app_host = _parsed.netloc or _parsed.path or ""

    logger.info(
        "daily_digest: collecting metrics for %s (env=%s host=%s)",
        report_date,
        environment,
        app_host,
    )

    sentry = await fetch_sentry_metrics(report_date)
    posthog = await fetch_posthog_metrics(report_date)
    db = await fetch_db_metrics(report_date)
    logfire = await fetch_logfire_metrics(report_date)

    correlations = build_correlations(sentry, posthog)

    payload = DigestPayload(
        report_date=report_date,
        sentry=sentry,
        posthog=posthog,
        db=db,
        logfire=logfire,
        correlations=correlations,
        environment=environment,
        app_host=app_host,
    )

    html, text = render_and_send(payload)
    await persist_report(report_date, html, payload)

    logger.info(
        "daily_digest: completed for %s env=%s — "
        "%d Sentry issues, %d PostHog sessions, "
        "%d correlations, Logfire available=%s",
        report_date,
        environment,
        len(sentry.top_issues),
        posthog.total_sessions,
        len(correlations),
        logfire.available,
    )
    return payload
