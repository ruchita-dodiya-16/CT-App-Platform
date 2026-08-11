"""
Sentry source — fetches issues and events via the Sentry REST API.

Free-tier note: the Issues and Events endpoints are available on all Sentry
plans. Rate limits on the free tier are generous for a daily digest
(~100 req/min). The token must have ``event:read`` and ``project:read``
scopes. Set SENTRY_API_TOKEN, SENTRY_ORG_SLUG, SENTRY_PROJECT_SLUGS.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from core.config import get_settings

logger = logging.getLogger(__name__)

_BASE = "https://sentry.io/api/0"


@dataclass
class SentryIssue:
    id: str
    title: str
    culprit: str
    level: str
    count: int
    url: str
    trace_id: Optional[str] = None
    session_id: Optional[str] = None


@dataclass
class SentryMetrics:
    report_date: date
    total_errors: int = 0
    new_issues: int = 0
    top_issues: list[SentryIssue] = field(default_factory=list)
    error: Optional[str] = None


@retry(
    retry=retry_if_exception_type(httpx.HTTPError),
    stop=stop_after_attempt(3),
    wait=wait_exponential(min=2, max=10),
    reraise=False,
)
async def _get(client: httpx.AsyncClient, url: str) -> list[dict]:
    resp = await client.get(url)
    resp.raise_for_status()
    return resp.json()


async def fetch_sentry_metrics(report_date: date) -> SentryMetrics:
    settings = get_settings()
    token = settings.SENTRY_API_TOKEN
    org = settings.SENTRY_ORG_SLUG
    project_slugs = [s.strip() for s in settings.SENTRY_PROJECT_SLUGS.split(",") if s.strip()]
    environment = settings.SENTRY_ENVIRONMENT  # filter to this environment only

    if not (token and org and project_slugs):
        logger.warning("sentry_source: not configured, returning empty metrics")
        return SentryMetrics(
            report_date=report_date,
            error="Not configured (SENTRY_API_TOKEN/ORG_SLUG/PROJECT_SLUGS)",
        )

    start = report_date.isoformat()
    end = (report_date + timedelta(days=1)).isoformat()

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    top_issues: list[SentryIssue] = []
    total_errors = 0
    new_issues = 0

    try:
        async with httpx.AsyncClient(headers=headers, timeout=30) as client:
            for slug in project_slugs:
                url = (
                    f"{_BASE}/projects/{org}/{slug}/issues/"
                    f"?query=is:unresolved&environment={environment}&start={start}&end={end}"
                    "&limit=25&sort=date"
                )
                issues = await _get(client, url)
                new_issues += len(issues)
                for issue in issues[:5]:
                    count = int(issue.get("count", 0))
                    total_errors += count
                    issue_url = f"https://sentry.io/organizations/{org}/issues/{issue['id']}/"
                    tags = {t["key"]: t["value"] for t in issue.get("tags", [])}
                    top_issues.append(
                        SentryIssue(
                            id=issue["id"],
                            title=issue.get("title", ""),
                            culprit=issue.get("culprit", ""),
                            level=issue.get("level", "error"),
                            count=count,
                            url=issue_url,
                            trace_id=tags.get("ct.trace_id"),
                            session_id=tags.get("ct.session_id"),
                        )
                    )

        top_issues.sort(key=lambda i: i.count, reverse=True)
        return SentryMetrics(
            report_date=report_date,
            total_errors=total_errors,
            new_issues=new_issues,
            top_issues=top_issues[:10],
        )

    except Exception as exc:
        logger.exception("sentry_source: failed to fetch metrics")
        return SentryMetrics(
            report_date=report_date,
            error=str(exc),
        )
