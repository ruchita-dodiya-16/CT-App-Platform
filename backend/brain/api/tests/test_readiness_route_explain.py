"""GET /v1/changes/{id}/readiness/explain."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import get_jwt_claims, get_llm_dependency, get_neo_dependency
from brain_assembler.strategies.readiness_explain import ReadinessExplainOutput

pytestmark = pytest.mark.asyncio


@pytest.fixture
def explain_neo(snapshot_payload_dict: dict) -> AsyncMock:
    mock = AsyncMock()
    mock.run_read.side_effect = [
        [{"change": {"id": "ch_1", "org_id": 1, "type": "change"}}],
        [{"atom": {"payload": snapshot_payload_dict}}],
    ]
    return mock


async def test_get_explain_populates_narrative(
    explain_neo: AsyncMock,
    claims,
    mock_audit_writer: AsyncMock,
) -> None:
    app.dependency_overrides[get_neo_dependency] = lambda: explain_neo
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    explain_out = ReadinessExplainOutput(
        narrative="This change is ready.",
        cited_atom_ids=["atm_ev"],
    )
    with patch(
        "brain_api.routes.readiness.run_readiness_explain",
        new=AsyncMock(return_value=explain_out),
    ):
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/v1/changes/ch_1/readiness/explain")
            assert response.status_code == 200
            assert response.json()["narrative"] == "This change is ready."
        finally:
            app.dependency_overrides.clear()


async def test_get_explain_degraded_when_strategy_fails(
    explain_neo: AsyncMock,
    claims,
    mock_audit_writer: AsyncMock,
) -> None:
    app.dependency_overrides[get_neo_dependency] = lambda: explain_neo
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    degraded = ReadinessExplainOutput(narrative=None, degraded=True, degraded_reason="llm_unavailable")
    with patch(
        "brain_api.routes.readiness.run_readiness_explain",
        new=AsyncMock(return_value=degraded),
    ):
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.get("/v1/changes/ch_1/readiness/explain")
            assert response.status_code == 200
            data = response.json()
            assert data["narrative"] is None
            assert data["degraded"] is True
        finally:
            app.dependency_overrides.clear()
