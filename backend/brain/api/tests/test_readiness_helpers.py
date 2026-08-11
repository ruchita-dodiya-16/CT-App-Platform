"""Unit tests for readiness route helpers (no HTTP stack beyond FastAPI)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from brain_api.app import app
from brain_api.dependencies.auth import JWTClaims
from brain_api.routes.readiness import (
    ReadinessReadResponse,
    _project_part11,
    _response_from_payload,
    get_jwt_claims,
    get_neo_dependency,
    get_redis_dependency,
)
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from linkers.readiness_scorer import DEFAULT_WEIGHTS


def _minimal_payload() -> ReadinessSnapshotPayload:
    return ReadinessSnapshotPayload(
        score=88,
        score_unit=0.88,
        band="ready",
        confidence=0.84,
        components=dict.fromkeys(DEFAULT_WEIGHTS, 0.88),
        weights=dict(DEFAULT_WEIGHTS),
        weights_version="prs_v2",
        sample_sizes=dict.fromkeys(DEFAULT_WEIGHTS, 1),
        freshness=dict.fromkeys(DEFAULT_WEIGHTS, 1.0),
        presence=dict.fromkeys(DEFAULT_WEIGHTS, True),
        computed_at=datetime.now(UTC),
        snapshot_atom_id="atm_snap",
    )


def test_response_from_payload_maps_all_fields() -> None:
    payload = _minimal_payload()
    response = _response_from_payload(change_id="chg_x", org_id=42, payload=payload)
    assert response.change_id == "chg_x"
    assert response.org_id == 42
    assert response.score == 88
    assert response.band == "ready"
    assert response.narrative is None


def test_project_part11_contains_eight_artefacts() -> None:
    payload = _minimal_payload()
    response = _response_from_payload(change_id="chg_x", org_id=42, payload=payload)
    change = {
        "payload": {"primary_owner": "alice"},
        "audit_chain_id": "audit_99",
        "primary_owner": "alice",
    }
    part11 = _project_part11(response, change)
    for key in (
        "author_identity",
        "basis_for_change",
        "evidence_of_review",
        "risk_assessment",
        "policy_conformance",
        "tamper_evident_audit",
        "decision_record",
        "reproducibility",
    ):
        assert key in part11
    assert part11["author_identity"] == "alice"
    assert part11["tamper_evident_audit"] == "audit_99"
    assert part11["reproducibility"]["weights_version"] == "prs_v2"


@pytest.mark.asyncio
async def test_get_readiness_cache_hit_skips_neo(
    mock_neo: AsyncMock,
    mock_redis: AsyncMock,
    claims: JWTClaims,
    mock_audit_writer: AsyncMock,
) -> None:
    cached = ReadinessReadResponse(
        change_id="ch_1",
        org_id=1,
        score=90,
        score_unit=0.9,
        band="ready",
        confidence=0.95,
        weights_version="prs_v2",
        components={},
        weights={},
        sample_sizes={},
        freshness={},
        presence={},
        reasons=[],
        contradictions=[],
        evidence_atom_ids=[],
        degraded=False,
        computed_at=datetime.now(UTC),
        snapshot_atom_id="atm_cached",
    )
    mock_redis.get_json.return_value = cached.model_dump(mode="json")
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_1/readiness")
        assert response.status_code == 200
        assert response.json()["snapshot_atom_id"] == "atm_cached"
        mock_neo.run_read.assert_not_called()
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_get_readiness_rate_limit_returns_429(
    mock_neo: AsyncMock,
    mock_redis: AsyncMock,
    claims: JWTClaims,
    mock_audit_writer: AsyncMock,
) -> None:
    mock_redis.client.incr.return_value = 601
    app.dependency_overrides[get_neo_dependency] = lambda: mock_neo
    app.dependency_overrides[get_redis_dependency] = lambda: mock_redis
    app.dependency_overrides[get_jwt_claims] = lambda: claims
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            response = await ac.get("/v1/changes/ch_1/readiness")
        assert response.status_code == 429
    finally:
        app.dependency_overrides.clear()
