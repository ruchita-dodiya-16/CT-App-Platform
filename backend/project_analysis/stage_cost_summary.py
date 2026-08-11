"""
Per-stage cost summary for project analysis pipeline runs.

Reads ``llm_call_audit_logs`` rows (already written per-call by ``llm_router``)
and produces a structured summary grouped by pipeline_stage.  The summary is
also emitted as structured log lines so it shows up in CloudWatch / Datadog
without requiring a DB query.

Usage (called from ``meta_orchestrator_agent._run_deterministic_pipeline_async``
at pipeline end, before returning)::

    from project_analysis.stage_cost_summary import log_stage_cost_summary
    await log_stage_cost_summary(project_id, run_start_monotonic)

The function is best-effort — any failure is silently logged and the pipeline
is not affected.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Optional

logger = logging.getLogger(__name__)


async def log_stage_cost_summary(
    project_id: int,
    run_start_monotonic: float,
    correlation_id: Optional[str] = None,
) -> dict[str, Any]:
    """Query audit logs for *project_id* since *run_start_monotonic* and emit
    a structured per-stage cost breakdown as a single log line.

    Returns the summary dict (empty dict on any error).
    """
    try:
        return await _build_and_log(project_id, run_start_monotonic, correlation_id)
    except Exception as exc:
        logger.debug("stage_cost_summary: non-fatal error for project_id=%s: %s", project_id, exc)
        return {}


async def _build_and_log(
    project_id: int,
    run_start_monotonic: float,
    correlation_id: Optional[str],
) -> dict[str, Any]:
    from datetime import datetime, timezone, timedelta

    from database.session import get_db_session

    # Convert monotonic start to a wall-clock lower bound with a small buffer
    elapsed_since_start = time.monotonic() - run_start_monotonic
    wall_start = datetime.now(timezone.utc) - timedelta(seconds=elapsed_since_start + 5)

    rows: list[dict[str, Any]] = []
    try:
        with get_db_session() as session:
            # Raw SQL for portability — avoids importing the ORM model here
            result = session.execute(
                """
                SELECT
                    pipeline_stage,
                    model_alias,
                    resolved_model,
                    SUM(input_tokens)  AS input_tokens,
                    SUM(output_tokens) AS output_tokens,
                    SUM(estimated_cost_usd) AS total_cost_usd,
                    COUNT(*) AS call_count
                FROM llm_call_audit_logs
                WHERE feature_name = 'project_analysis'
                  AND project_id = :pid
                  AND called_at >= :since
                GROUP BY pipeline_stage, model_alias, resolved_model
                ORDER BY total_cost_usd DESC NULLS LAST
                """,
                {"pid": str(project_id), "since": wall_start},
            )
            for row in result:
                rows.append(
                    {
                        "stage": row[0] or "unknown",
                        "alias": row[1] or "unknown",
                        "resolved_model": row[2] or "unknown",
                        "input_tokens": int(row[3] or 0),
                        "output_tokens": int(row[4] or 0),
                        "total_cost_usd": float(row[5] or 0.0),
                        "call_count": int(row[6] or 0),
                    }
                )
    except Exception as db_exc:
        logger.debug("stage_cost_summary: DB query failed for project_id=%s: %s", project_id, db_exc)
        return {}

    total_cost = sum(r["total_cost_usd"] for r in rows)
    total_tokens = sum(r["input_tokens"] + r["output_tokens"] for r in rows)

    summary: dict[str, Any] = {
        "project_id": project_id,
        "correlation_id": correlation_id or "",
        "total_cost_usd": round(total_cost, 6),
        "total_tokens": total_tokens,
        "stages": rows,
    }

    if rows:
        logger.info(
            "PROJECT_ANALYSIS_COST_SUMMARY project_id=%s correlation_id=%s "
            "total_cost_usd=%.4f total_tokens=%d stage_count=%d",
            project_id,
            correlation_id or "",
            total_cost,
            total_tokens,
            len(rows),
        )
        for r in rows:
            logger.info(
                "  stage=%-20s alias=%-20s model=%-40s "
                "in=%d out=%d cost_usd=%.4f calls=%d",
                r["stage"],
                r["alias"],
                r["resolved_model"],
                r["input_tokens"],
                r["output_tokens"],
                r["total_cost_usd"],
                r["call_count"],
            )
        if total_cost > 5.0:
            logger.warning(
                "PROJECT_ANALYSIS_HIGH_COST project_id=%s total_cost_usd=%.4f "
                "(target ~$2.00 per run — review stage breakdown above)",
                project_id,
                total_cost,
            )

    return summary
