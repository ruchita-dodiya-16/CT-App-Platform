"""Cross-tenant readiness access returns 404."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import get_jwt_claims, get_neo_dependency, get_redis_dependency

pytestmark = pytest.mark.asyncio


async def test_cross_tenant_returns_404_never_403(claims, mock_redis, mock_audit_writer) -> None:
    neo = AsyncMock()

    def _run_read(query: str, params: dict, **kwargs) -> list:
        if params.get("org_id") == 1 and params.get("cid") == "ch_org_b":
            return []
        return [{"change": {"id": "ch_org_b", "org_id": 2, "type": "change"}}]

    neo.run_read.side_effect = _run_read
    app.dependency_overrides[get_neo_dependency] = lambda: neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_org_b/readiness")
        assert response.status_code == 404
    finally:
        app.dependency_overrides.clear()
