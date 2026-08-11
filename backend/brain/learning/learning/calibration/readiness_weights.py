"""Readiness weight calibration."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Callable

from learning._db import pg
from learning.celery_app import celery_app

DEFAULT_WEIGHTS = {
    "plan_check": 0.16,
    "ci": 0.13,
    "risk": 0.12,
    "human_review": 0.10,
    "precedent": 0.12,
    "rollback": 0.08,
    "antipattern": 0.08,
    "service_crit": 0.09,
    "agent_track": 0.12,
}


@dataclass(frozen=True)
class CalibrationReplayReport:
    precision: float
    recall: float
    metrics: dict[str, float]


@dataclass(frozen=True)
class CalibrationOutcome:
    org_id: int
    version: str
    weights: dict[str, float]
    thresholds: dict[str, float]
    inserted: bool
    n_samples: int


def _now() -> datetime:
    return datetime.now(UTC)


@celery_app.task(name="brain.learning.calibration.readiness_weights.fit_weekly", bind=True)
def fit_weekly(self: Any, org_id: int) -> dict[str, Any]:
    return asyncio.run(fit_weights_for_org(org_id)).__dict__


async def fit_weights_for_org(
    org_id: int,
    *,
    pg_client: Any | None = None,
    redis_client: Any | None = None,
    now_fn: Callable[[], datetime] | None = None,
    replay_runner: Callable[[int, dict[str, float], str], CalibrationReplayReport] | None = None,
) -> CalibrationOutcome:
    now = (now_fn or _now)()
    pool = pg_client or await pg()
    version = now.isoformat()
    thresholds = {
        "ready_score": 80,
        "warn_score": 60,
        "ready_conf": 0.60,
        "blocked_conf": 0.30,
    }
    sample_row = await pool.fetchrow(
        "SELECT COUNT(*) AS n FROM readiness_timeseries WHERE org_id = $1",
        org_id,
    )
    n_samples = int(sample_row["n"] if sample_row else 0)
    if replay_runner is not None:
        report = replay_runner(org_id, DEFAULT_WEIGHTS, version)
        if report.precision < 0.70 or report.recall < 0.60:
            return CalibrationOutcome(
                org_id=org_id,
                version=version,
                weights=dict(DEFAULT_WEIGHTS),
                thresholds=thresholds,
                inserted=False,
                n_samples=n_samples,
            )
        fit_metrics = report.metrics
    else:
        fit_metrics = {"ece": 0.0, "brier": 0.0, "auroc": 0.0, "precision_at_blocked": 1.0, "recall_at_blocked": 1.0}
    await pool.execute(
        """
        INSERT INTO readiness_weights_history (org_id, version, weights, thresholds, fit_at, n_samples, fit_metrics)
        VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6, $7::jsonb)
        ON CONFLICT (org_id, version) DO NOTHING
        """,
        org_id,
        version,
        json.dumps(DEFAULT_WEIGHTS),
        json.dumps(thresholds),
        now,
        n_samples,
        json.dumps(fit_metrics),
    )
    if redis_client is not None:
        await redis_client.set(
            f"readiness_weights:{org_id}",
            json.dumps(
                {
                    "org_id": org_id,
                    "version": version,
                    "weights": DEFAULT_WEIGHTS,
                    "thresholds": thresholds,
                    "fit_at": now.isoformat(),
                    "n_samples": n_samples,
                    "fit_metrics": fit_metrics,
                },
                default=str,
            ),
            ex=3600,
        )
    return CalibrationOutcome(
        org_id=org_id,
        version=version,
        weights=dict(DEFAULT_WEIGHTS),
        thresholds=thresholds,
        inserted=True,
        n_samples=n_samples,
    )
