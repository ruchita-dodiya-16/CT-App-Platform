"""GET /v1/changes/{id}/readiness."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import get_jwt_claims, get_neo_dependency, get_redis_dependency

pytestmark = pytest.mark.asyncio


async def test_get_latest_returns_canonical_payload(
    mock_neo: AsyncMock,
    mock_redis: AsyncMock,
    claims,
    mock_audit_writer: AsyncMock,
) -> None:
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_1/readiness")
        assert response.status_code == 200
        data = response.json()
        assert data["schema_version"] == "readiness.v2"
        assert data["narrative"] is None
        assert data["score"] == 85

        mock_neo.run_read.side_effect = [[]]
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_missing/readiness")
        assert response.status_code == 404

        mock_neo.run_read.side_effect = Exception("Neo4j down")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_1/readiness")
        assert response.status_code == 503
    finally:
        app.dependency_overrides.clear()
