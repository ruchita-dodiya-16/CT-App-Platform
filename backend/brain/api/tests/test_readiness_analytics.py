"""Readiness analytics routes."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import get_jwt_claims
from linkers.readiness_scorer import DEFAULT_WEIGHTS

pytestmark = pytest.mark.asyncio


async def test_timeseries_and_weights_endpoints(
    claims,
    mock_audit_writer,
) -> None:
    mock_audit_writer.pool.fetch.return_value = [
        {
            "sprint_id": "sp_1",
            "n_changes": 10,
            "mean_score": 85.5,
            "pct_ready": 0.8,
            "pct_warn": 0.1,
            "pct_blocked": 0.1,
            "mean_confidence": 0.9,
        }
    ]
    mock_audit_writer.pool.fetchrow.return_value = {
        "org_id": 1,
        "version": "prs_v2",
        "weights": {
            "plan_check": 0.16,
            "ci": 0.13,
            "risk": 0.12,
            "human_review": 0.10,
            "precedent": 0.12,
            "rollback": 0.08,
            "antipattern": 0.08,
            "service_crit": 0.09,
            "agent_track": 0.12,
        },
        "thresholds": {},
        "fit_at": datetime.now(UTC),
        "n_samples": 100,
        "fit_metrics": {},
    }
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/readiness/timeseries?view=sprint&from=2026-05-01&to=2026-05-31")
        assert response.status_code == 200
        data = response.json()
        assert data["view"] == "sprint"
        assert data["items"][0]["n_changes"] == 10

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/readiness/weights")
        assert response.status_code == 200
        assert response.json()["version"] == "prs_v2"
    finally:
        app.dependency_overrides.clear()
