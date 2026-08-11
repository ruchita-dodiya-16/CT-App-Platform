"""DB-backed telemetry aggregates for governance."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import List

from sqlalchemy import Integer, cast, func, literal_column
from sqlalchemy.orm import Session

from api.v1.schemas.governance import AuditAnalyticsResponse, COGSReport, DimensionCount, TimelineBucket
from database.models.governance_models import AgentTrace


class TelemetryService:
    @staticmethod
    def get_cogs_report(db: Session, org_id: int, period_days: int) -> COGSReport:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=period_days)
        q = db.query(AgentTrace).filter(
            AgentTrace.org_id == org_id,
            AgentTrace.created_at >= start,
        )
        total_traces = q.count()
        token_sum = (
            db.query(func.coalesce(func.sum(AgentTrace.token_usage), 0))
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.created_at >= start,
            )
            .scalar()
        )
        by_verdict_rows = (
            db.query(AgentTrace.verdict, func.count())
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.created_at >= start,
            )
            .group_by(AgentTrace.verdict)
            .all()
        )
        by_verdict = {str(v): int(c) for v, c in by_verdict_rows}
        est_cost = float(token_sum or 0) * 1e-6 * 0.002
        return COGSReport(
            org_id=org_id,
            period_start=start,
            period_end=end,
            total_traces=total_traces,
            total_tokens=int(token_sum or 0),
            estimated_cost_usd=round(est_cost, 6),
            by_agent={},
            by_verdict=by_verdict,
        )

    @staticmethod
    def get_audit_analytics(db: Session, org_id: int, period_days: int) -> AuditAnalyticsResponse:
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=period_days)

        def _dimension_counts(group_col) -> List[DimensionCount]:
            """Aggregate traces grouped by a string dimension column."""
            rows = (
                db.query(
                    group_col,
                    func.count(AgentTrace.id).label("traces"),
                    func.coalesce(func.sum(AgentTrace.token_usage), 0).label("tokens"),
                    func.sum(cast(AgentTrace.verdict == "block", Integer)).label("blocks"),
                    func.sum(cast(AgentTrace.verdict == "warn", Integer)).label("warns"),
                )
                .filter(
                    AgentTrace.org_id == org_id,
                    AgentTrace.created_at >= start,
                    group_col.isnot(None),
                )
                .group_by(group_col)
                .order_by(func.count(AgentTrace.id).desc())
                .limit(50)
                .all()
            )
            result = []
            for row in rows:
                tokens = int(row.tokens or 0)
                result.append(
                    DimensionCount(
                        name=str(row[0]) if row[0] else "unknown",
                        traces=int(row.traces),
                        tokens=tokens,
                        cost_usd=round(tokens * 1e-6 * 0.002, 6),
                        blocks=int(row.blocks or 0),
                        warns=int(row.warns or 0),
                    )
                )
            return result

        by_user = _dimension_counts(AgentTrace.user_email)
        by_repo = _dimension_counts(AgentTrace.repo_name)
        by_branch = _dimension_counts(AgentTrace.branch_name)
        by_ide = _dimension_counts(AgentTrace.ide_source)

        # Daily timeline bucketed by day.
        #
        # NOTE: We pass ``literal_column("'day'")`` (an inlined SQL literal)
        # rather than the Python string ``"day"`` to ``date_trunc``.  With a
        # Python string SQLAlchemy emits three independent bind parameters
        # (``$1``/``$2``/``$3``) for the SELECT/GROUP BY/ORDER BY occurrences,
        # and Postgres refuses to treat
        # ``date_trunc($1, created_at) == date_trunc($2, created_at)`` as the
        # same GROUP BY expression — raising::
        #
        #     column "agent_traces.created_at" must appear in the GROUP BY
        #     clause or be used in an aggregate function
        #
        # Inlining the literal yields a single, textually identical
        # expression everywhere it appears, satisfying the functional
        # dependency check.
        period = func.date_trunc(literal_column("'day'"), AgentTrace.created_at)
        timeline_rows = (
            db.query(
                period.label("period"),
                func.count(AgentTrace.id).label("traces"),
                func.coalesce(func.sum(AgentTrace.token_usage), 0).label("tokens"),
                func.sum(cast(AgentTrace.verdict == "block", Integer)).label("blocks"),
                func.sum(cast(AgentTrace.verdict == "warn", Integer)).label("warns"),
            )
            .filter(AgentTrace.org_id == org_id, AgentTrace.created_at >= start)
            .group_by(period)
            .order_by(period)
            .all()
        )
        timeline = [
            TimelineBucket(
                period=row.period.strftime("%Y-%m-%d") if row.period else "",
                traces=int(row.traces),
                tokens=int(row.tokens or 0),
                blocks=int(row.blocks or 0),
                warns=int(row.warns or 0),
            )
            for row in timeline_rows
        ]

        # Verdict breakdown — full (all event types).
        verdict_rows = (
            db.query(AgentTrace.verdict, func.count(AgentTrace.id))
            .filter(AgentTrace.org_id == org_id, AgentTrace.created_at >= start)
            .group_by(AgentTrace.verdict)
            .all()
        )
        by_verdict: dict[str, int] = {"allow": 0, "block": 0, "warn": 0, "monitor": 0}
        for verdict, count in verdict_rows:
            key = str(verdict).lower() if verdict else "allow"
            by_verdict[key] = by_verdict.get(key, 0) + int(count)

        # Verdict breakdown — filtered to key governance events only.
        # afterFileEdit / afterShellExecution / stop are informational and
        # should not inflate the top-level KPI counters.
        _KEY_EVENTS = ("beforeShellExecution", "beforeMCPExecution", "beforeSubmitPrompt")
        key_verdict_rows = (
            db.query(AgentTrace.verdict, func.count(AgentTrace.id))
            .filter(
                AgentTrace.org_id == org_id,
                AgentTrace.created_at >= start,
                AgentTrace.event_type.in_(_KEY_EVENTS),
            )
            .group_by(AgentTrace.verdict)
            .all()
        )
        by_verdict_key_events: dict[str, int] = {"allow": 0, "block": 0, "warn": 0, "monitor": 0}
        for verdict, count in key_verdict_rows:
            key = str(verdict).lower() if verdict else "allow"
            by_verdict_key_events[key] = by_verdict_key_events.get(key, 0) + int(count)

        return AuditAnalyticsResponse(
            org_id=org_id,
            period_start=start,
            period_end=end,
            by_verdict=by_verdict,
            by_verdict_key_events=by_verdict_key_events,
            by_user=by_user,
            by_repo=by_repo,
            by_branch=by_branch,
            by_ide=by_ide,
            timeline=timeline,
        )
