"""
PostHog source — fetches product analytics via the HogQL Query API.

Free-tier note: the Query API is available on all PostHog plans. It uses
the personal API key (POSTHOG_PERSONAL_API_KEY) with Query-Read permission
and the numeric project ID (POSTHOG_PROJECT_ID).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional
from urllib.parse import urlparse

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from core.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class GeoEntry:
    country: str
    sessions: int


@dataclass
class PageEntry:
    pathname: str
    views: int


@dataclass
class PostHogMetrics:
    report_date: date
    unique_users: int = 0
    total_sessions: int = 0
    total_pageviews: int = 0
    top_pages: list[PageEntry] = field(default_factory=list)
    top_countries: list[GeoEntry] = field(default_factory=list)
    session_ids: list[str] = field(default_factory=list)
    error: Optional[str] = None


@retry(
    retry=retry_if_exception_type(httpx.HTTPError),
    stop=stop_after_attempt(3),
    wait=wait_exponential(min=2, max=10),
    reraise=False,
)
async def _hogql(
    client: httpx.AsyncClient,
    project_id: str,
    query: str,
) -> list[list]:
    url = f"https://app.posthog.com/api/projects/{project_id}/query/"
    payload = {"query": {"kind": "HogQLQuery", "query": query}}
    resp = await client.post(url, json=payload)
    resp.raise_for_status()
    data = resp.json()
    return data.get("results", [])


async def fetch_posthog_metrics(report_date: date) -> PostHogMetrics:
    settings = get_settings()
    token = settings.POSTHOG_PERSONAL_API_KEY
    project_id = settings.POSTHOG_PROJECT_ID

    if not (token and project_id):
        logger.warning("posthog_source: not configured, returning empty metrics")
        return PostHogMetrics(
            report_date=report_date,
            error=("Not configured (POSTHOG_PERSONAL_API_KEY/PROJECT_ID)"),
        )

    # Derive the hostname from FRONTEND_URL so queries are scoped to this
    # environment only (e.g. dev-app.cognitivtrust.com vs app.cognitivtrust.com).
    # PostHog captures $host automatically on every frontend event.
    _parsed = urlparse(settings.FRONTEND_URL)
    app_host = _parsed.netloc or _parsed.path or ""
    # $host is captured automatically by the PostHog JS SDK on every frontend event.
    # Filtering by it scopes the digest to this environment's traffic only.
    host_filter = f"AND properties['$host'] = '{app_host}'" if app_host else ""

    logger.info(
        "posthog_source: scoping to host=%s environment=%s",
        app_host or "(all)",
        settings.SENTRY_ENVIRONMENT,
    )

    start = report_date.isoformat()
    end = (report_date + timedelta(days=1)).isoformat()

    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(headers=headers, timeout=30) as client:
            sessions_rows = await _hogql(
                client,
                project_id,
                f"SELECT count(distinct properties['$session_id']) as sessions, "
                f"count(distinct distinct_id) as users "
                f"FROM events "
                f"WHERE timestamp >= '{start}' AND timestamp < '{end}' "
                f"{host_filter}",
            )
            total_sessions = 0
            unique_users = 0
            if sessions_rows:
                total_sessions = int(sessions_rows[0][0] or 0)
                unique_users = int(sessions_rows[0][1] or 0)

            pageview_rows = await _hogql(
                client,
                project_id,
                f"SELECT count() as views "
                f"FROM events "
                f"WHERE event = '$pageview' "
                f"AND timestamp >= '{start}' AND timestamp < '{end}' "
                f"{host_filter}",
            )
            total_pageviews = int(pageview_rows[0][0]) if pageview_rows else 0

            top_pages_rows = await _hogql(
                client,
                project_id,
                f"SELECT properties['$pathname'], count() as views "
                f"FROM events "
                f"WHERE event = '$pageview' "
                f"AND timestamp >= '{start}' AND timestamp < '{end}' "
                f"{host_filter} "
                f"GROUP BY properties['$pathname'] "
                f"ORDER BY views DESC "
                f"LIMIT 10",
            )
            top_pages = [PageEntry(pathname=str(r[0] or ""), views=int(r[1])) for r in top_pages_rows]

            geo_rows = await _hogql(
                client,
                project_id,
                f"SELECT properties['$geoip_country_name'], "
                f"count(distinct properties['$session_id']) as sessions "
                f"FROM events "
                f"WHERE timestamp >= '{start}' AND timestamp < '{end}' "
                f"{host_filter} "
                f"AND properties['$geoip_country_name'] IS NOT NULL "
                f"GROUP BY properties['$geoip_country_name'] "
                f"ORDER BY sessions DESC "
                f"LIMIT 10",
            )
            top_countries = [GeoEntry(country=str(r[0] or "Unknown"), sessions=int(r[1])) for r in geo_rows]

            session_id_rows = await _hogql(
                client,
                project_id,
                f"SELECT distinct properties['$session_id'] "
                f"FROM events "
                f"WHERE event = '$pageview' "
                f"AND timestamp >= '{start}' AND timestamp < '{end}' "
                f"{host_filter} "
                f"AND properties['$session_id'] IS NOT NULL "
                f"LIMIT 500",
            )
            session_ids = [str(r[0]) for r in session_id_rows if r[0]]

        return PostHogMetrics(
            report_date=report_date,
            unique_users=unique_users,
            total_sessions=total_sessions,
            total_pageviews=total_pageviews,
            top_pages=top_pages,
            top_countries=top_countries,
            session_ids=session_ids,
        )

    except Exception as exc:
        logger.exception("posthog_source: failed to fetch metrics")
        return PostHogMetrics(
            report_date=report_date,
            error=str(exc),
        )
