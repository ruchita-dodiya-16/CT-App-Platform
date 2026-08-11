"""POST /v1/changes/{id}/readiness/recompute."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import (
    get_jwt_claims,
    get_now_fn,
    get_redis_dependency,
    get_redpanda_dependency,
)

pytestmark = pytest.mark.asyncio


@pytest.fixture
def redpanda_producer() -> AsyncMock:
    return AsyncMock()


async def test_admin_recompute_debounces_second_emit(
    mock_redis: AsyncMock,
    redpanda_producer: AsyncMock,
    claims,
    mock_audit_writer: AsyncMock,
) -> None:
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_redpanda_dependency] = lambda: redpanda_producer
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    app.dependency_overrides[get_now_fn] = lambda: lambda: datetime.now(UTC)
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.post("/v1/changes/ch_1/readiness/recompute")
        assert response.status_code == 202
        assert response.json()["accepted"] is True
        assert redpanda_producer.emit.call_count == 1

        mock_redis.client.set.return_value = None
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.post("/v1/changes/ch_1/readiness/recompute")
        assert response.status_code == 202
        assert response.json()["accepted"] is False
        assert redpanda_producer.emit.call_count == 1
    finally:
        app.dependency_overrides.clear()


async def test_recompute_requires_admin(
    mock_redis: AsyncMock,
    redpanda_producer: AsyncMock,
    member_claims,
    mock_audit_writer: AsyncMock,
) -> None:
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_redpanda_dependency] = lambda: redpanda_producer
    app.dependency_overrides[get_jwt_claims] = lambda: member_claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.post("/v1/changes/ch_1/readiness/recompute")
        assert response.status_code == 403
    finally:
        app.dependency_overrides.clear()
