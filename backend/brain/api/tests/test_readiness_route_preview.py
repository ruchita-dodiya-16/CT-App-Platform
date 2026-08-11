"""POST /v1/changes/{id}/readiness/preview."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.routes.readiness import get_jwt_claims, get_neo_dependency, get_now_fn, get_redis_dependency
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from linkers.readiness_scorer import DEFAULT_WEIGHTS

pytestmark = pytest.mark.asyncio

_COMPONENTS = dict.fromkeys(DEFAULT_WEIGHTS, 0.8)


def _preview_payload() -> ReadinessSnapshotPayload:
    return ReadinessSnapshotPayload(
        score=85,
        score_unit=0.85,
        band="ready",
        confidence=0.9,
        weights_version="prs_v2",
        components=_COMPONENTS,
        weights=dict(DEFAULT_WEIGHTS),
        sample_sizes=dict.fromkeys(DEFAULT_WEIGHTS, 1),
        freshness=dict.fromkeys(DEFAULT_WEIGHTS, 1.0),
        presence=dict.fromkeys(DEFAULT_WEIGHTS, True),
        reasons=[],
        contradictions=[],
        precedents=[],
        evidence_atom_ids=[],
        degraded=False,
        compute_latency_ms=10,
        computed_at=datetime.now(UTC),
        snapshot_atom_id=None,
        triggering_event_kind="preview",
    )


async def test_preview_returns_preview_kind(
    mock_neo: AsyncMock,
    mock_redis: AsyncMock,
    claims,
    mock_audit_writer: AsyncMock,
) -> None:
    mock_neo.run_read.return_value = [{"change": {"id": "ch_1", "org_id": 1, "type": "change"}}]
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    app.dependency_overrides[get_now_fn] = lambda: lambda: datetime.now(UTC)
    body = {
        "agent": {"id": "ag_1", "kind": "custom"},
        "proposed_action": {"kind": "code_edit", "summary": "test"},
    }
    with patch(
        "brain_api.routes.readiness.run_readiness_preview",
        new=AsyncMock(return_value=_preview_payload()),
    ):
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
                response = await ac.post("/v1/changes/ch_1/readiness/preview", json=body)
            assert response.status_code == 200
            assert response.json()["triggering_event_kind"] == "preview"
            assert response.json()["snapshot_atom_id"] is None
        finally:
            app.dependency_overrides.clear()
