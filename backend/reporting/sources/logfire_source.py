"""
Logfire source — fetches AI observability and runtime health metrics
via the Logfire Query API (AsyncLogfireQueryClient).

Requires:
  LOGFIRE_READ_TOKEN — Logfire read token (Query Read scope)
  LOGFIRE_ORG        — Logfire organisation slug
  LOGFIRE_PROJECT    — Logfire project slug

Falls back to a "Logfire pending" placeholder when the read token is absent
or OBSERVABILITY_BACKEND is not "logfire", so the daily digest always renders.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Optional

from core.config import get_settings

logger = logging.getLogger(__name__)

_UNAVAILABLE = "Logfire pending"


@dataclass
class AgentRow:
    agent: str
    runs: int
    errors: int
    p50_ms: float
    p95_ms: float
    in_tokens: int
    out_tokens: int

    @property
    def total_tokens(self) -> int:
        return self.in_tokens + self.out_tokens

    @property
    def error_rate(self) -> float:
        return self.errors / self.runs if self.runs else 0.0


@dataclass
class LogfireMetrics:
    report_date: date
    ai_workflows_run: int = 0
    ai_total_tokens: int = 0
    ai_error_rate: float = 0.0
    ai_agents: list[AgentRow] = field(default_factory=list)
    p95_api_latency_ms: Optional[float] = None
    celery_failure_rate: Optional[float] = None
    runtime_health: str = _UNAVAILABLE
    trace_link_base: Optional[str] = None
    available: bool = False
    error: Optional[str] = None


def trace_link(trace_id: str) -> str:
    """Return a Logfire UI deep-link for the given W3C trace_id."""
    settings = get_settings()
    org = settings.LOGFIRE_ORG
    proj = settings.LOGFIRE_PROJECT
    return f"https://logfire.pydantic.dev/{org}/{proj}/traces/{trace_id}"


async def fetch_logfire_metrics(
    report_date: date,
) -> LogfireMetrics:
    """Fetch AI observability + runtime health for *report_date*.

    Returns a populated LogfireMetrics on success, or a placeholder
    object when Logfire is not configured / unavailable.
    """
    settings = get_settings()
    read_token = settings.LOGFIRE_READ_TOKEN

    if not read_token:
        logger.debug("logfire_source: LOGFIRE_READ_TOKEN not set")
        return LogfireMetrics(report_date=report_date, error=_UNAVAILABLE)

    if settings.OBSERVABILITY_BACKEND != "logfire":
        logger.debug(
            "logfire_source: OBSERVABILITY_BACKEND=%s, not logfire — skipping query",
            settings.OBSERVABILITY_BACKEND,
        )
        return LogfireMetrics(
            report_date=report_date,
            error="OBSERVABILITY_BACKEND is not logfire",
        )

    try:
        from logfire.query_client import (
            AsyncLogfireQueryClient,
        )
    except ImportError:
        logger.warning("logfire_source: logfire not installed")
        return LogfireMetrics(report_date=report_date, error="logfire not installed")

    day_str = report_date.isoformat()
    next_day = (report_date + timedelta(days=1)).isoformat()

    ai_sql = f"""
        SELECT
            attributes->>'ct.agent.name'  AS agent,
            COUNT(*)                       AS runs,
            SUM(
                CASE WHEN attributes->>'ct.agent.status' = 'error'
                     THEN 1 ELSE 0
                END
            )                              AS errors,
            ROUND(
                PERCENTILE_CONT(0.5)
                    WITHIN GROUP (ORDER BY duration_ms)::numeric,
                2
            )                              AS p50_ms,
            ROUND(
                PERCENTILE_CONT(0.95)
                    WITHIN GROUP (ORDER BY duration_ms)::numeric,
                2
            )                              AS p95_ms,
            COALESCE(
                SUM((attributes->>'llm.input_tokens')::bigint), 0
            )                              AS in_tokens,
            COALESCE(
                SUM((attributes->>'llm.output_tokens')::bigint), 0
            )                              AS out_tokens
        FROM records
        WHERE start_timestamp::date >= '{day_str}'
          AND start_timestamp::date  < '{next_day}'
          AND attributes ? 'ct.agent.name'
        GROUP BY agent
        ORDER BY runs DESC
        LIMIT 20
    """

    runtime_sql = f"""
        SELECT
            ROUND(
                PERCENTILE_CONT(0.95)
                    WITHIN GROUP (ORDER BY duration_ms)::numeric,
                2
            )  AS p95_api_ms,
            COUNT(*) FILTER (
                WHERE attributes->>'http.status_code' >= '500'
                AND   attributes->>'http.status_code' <  '600'
            ) / NULLIF(COUNT(*), 0.0) * 100.0  AS error_pct
        FROM records
        WHERE start_timestamp::date >= '{day_str}'
          AND start_timestamp::date  < '{next_day}'
          AND attributes ? 'http.method'
        LIMIT 1
    """

    from datetime import datetime, timezone

    day_dt = datetime(report_date.year, report_date.month, report_date.day, tzinfo=timezone.utc)
    next_day_dt = day_dt + timedelta(days=1)

    try:
        async with AsyncLogfireQueryClient(
            read_token=read_token,
        ) as client:
            ai_rows = await client.query_json_rows(
                sql=ai_sql,
                min_timestamp=day_dt,
                max_timestamp=next_day_dt,
            )
            rt_rows = await client.query_json_rows(
                sql=runtime_sql,
                min_timestamp=day_dt,
                max_timestamp=next_day_dt,
            )
    except AssertionError as exc:
        # The Logfire SDK uses bare `assert response.status_code == 200` for
        # HTTP error handling.  An "Invalid token" / 401 response raises
        # AssertionError here — this is a configuration issue, not a code bug.
        # Log at WARNING so Sentry does not fire a daily alert for expired tokens.  # noqa: E501
        err_body = exc.args[0] if exc.args else b""
        if b"Invalid token" in err_body or "Invalid token" in str(err_body):
            logger.warning(
                "logfire_source: Logfire auth failed — "
                "LOGFIRE_READ_TOKEN may be expired or invalid. "
                "Daily digest will render without Logfire data."
            )
        else:
            logger.exception("logfire_source: query failed (assertion)")
        return LogfireMetrics(report_date=report_date, error=str(exc))
    except Exception as exc:
        logger.exception("logfire_source: query failed")
        return LogfireMetrics(report_date=report_date, error=str(exc))

    agents: list[AgentRow] = []
    total_runs = 0
    total_tokens = 0
    total_errors = 0

    for row in ai_rows:
        a = AgentRow(
            agent=str(row.get("agent") or "unknown"),
            runs=int(row.get("runs") or 0),
            errors=int(row.get("errors") or 0),
            p50_ms=float(row.get("p50_ms") or 0.0),
            p95_ms=float(row.get("p95_ms") or 0.0),
            in_tokens=int(row.get("in_tokens") or 0),
            out_tokens=int(row.get("out_tokens") or 0),
        )
        agents.append(a)
        total_runs += a.runs
        total_tokens += a.total_tokens
        total_errors += a.errors

    ai_error_rate = total_errors / total_runs if total_runs else 0.0

    p95_api: Optional[float] = None
    celery_fail: Optional[float] = None
    health = "OK"

    if rt_rows:
        row = rt_rows[0]
        p95_val = row.get("p95_api_ms")
        p95_api = float(p95_val) if p95_val is not None else None
        err_pct = float(row.get("error_pct") or 0.0)
        celery_fail = err_pct
        if err_pct > 5:
            health = f"⚠ {err_pct:.1f}% 5xx rate"

    org = settings.LOGFIRE_ORG
    proj = settings.LOGFIRE_PROJECT
    link_base = f"https://logfire.pydantic.dev/{org}/{proj}/traces"

    return LogfireMetrics(
        report_date=report_date,
        ai_workflows_run=total_runs,
        ai_total_tokens=total_tokens,
        ai_error_rate=ai_error_rate,
        ai_agents=agents,
        p95_api_latency_ms=p95_api,
        celery_failure_rate=celery_fail,
        runtime_health=health,
        trace_link_base=link_base,
        available=True,
    )
