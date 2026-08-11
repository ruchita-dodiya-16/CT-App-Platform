"""GET /v1/changes/{id}/readiness/history."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import get_jwt_claims

pytestmark = pytest.mark.asyncio


async def test_history_paginates_by_cursor(
    mock_neo: AsyncMock,
    claims,
    mock_audit_writer: AsyncMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _neo_client() -> AsyncMock:
        return mock_neo

    monkeypatch.setattr("brain_api.routes.readiness.neo4j_client", _neo_client)
    mock_audit_writer.pool.fetch.return_value = [
        {
            "snapshot_atom_id": "atm_1",
            "computed_at": datetime(2026, 5, 18, 12, 0, 0, tzinfo=UTC),
            "score": 85,
            "band": "ready",
            "confidence": 0.9,
            "weights_version": "prs_v2",
            "triggering_atom_id": "atm_evt",
            "degraded": False,
        }
    ]
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_1/readiness/history?limit=50")
        assert response.status_code == 200
        data = response.json()
        assert len(data["items"]) == 1
        assert data["items"][0]["snapshot_atom_id"] == "atm_1"

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_1/readiness/history?limit=250")
        assert response.status_code == 422
    finally:
        app.dependency_overrides.clear()
