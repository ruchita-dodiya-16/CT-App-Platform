"""Shared fixtures for brain-api route tests (no external services required)."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from brain_api.dependencies.auth import JWTClaims


@pytest.fixture
def claims() -> JWTClaims:
    return JWTClaims(sub="user_1", org_id=1, role="admin", request_id="req_1")


@pytest.fixture
def member_claims() -> JWTClaims:
    return JWTClaims(sub="user_2", org_id=1, role="member", request_id="req_2")


@pytest.fixture
def mock_audit_writer(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    """Audit writer with a mock asyncpg pool (history, analytics, recompute)."""
    mock_aw = AsyncMock()
    mock_aw.pool.fetch.return_value = []
    mock_aw.pool.fetchrow.return_value = None
    mock_aw.append = AsyncMock()
    monkeypatch.setattr("brain_api.routes.readiness.audit_writer", AsyncMock(return_value=mock_aw))
    monkeypatch.setattr(
        "brain_api.routes.readiness_analytics.audit_writer",
        AsyncMock(return_value=mock_aw),
    )
    return mock_aw


@pytest.fixture
def mock_redis() -> AsyncMock:
    mock = AsyncMock()
    mock.get_json.return_value = None
    mock.client.incr.return_value = 1
    mock.client.expire.return_value = True
    mock.client.get.return_value = None
    mock.client.set.return_value = True
    mock.client.ttl.return_value = 30

    def _ns(key: str) -> str:
        return key

    mock._ns = _ns  # noqa: SLF001
    return mock


@pytest.fixture
def snapshot_payload_dict() -> dict:
    from linkers.readiness_scorer import DEFAULT_WEIGHTS

    components = dict.fromkeys(DEFAULT_WEIGHTS, 0.85)
    return {
        "schema_version": "readiness.v2",
        "score": 85,
        "score_unit": 0.85,
        "band": "ready",
        "confidence": 0.9,
        "weights_version": "prs_v2",
        "components": components,
        "weights": dict(DEFAULT_WEIGHTS),
        "sample_sizes": dict.fromkeys(DEFAULT_WEIGHTS, 1),
        "freshness": dict.fromkeys(DEFAULT_WEIGHTS, 1.0),
        "presence": dict.fromkeys(DEFAULT_WEIGHTS, True),
        "missing_signals": [],
        "reasons": [],
        "contradictions": [],
        "precedents": [],
        "evidence_atom_ids": ["atm_ev"],
        "degraded": False,
        "compute_latency_ms": 10,
        "computed_at": datetime.now(UTC).isoformat(),
        "snapshot_atom_id": "atm_1",
    }


@pytest.fixture
def mock_neo(snapshot_payload_dict: dict) -> AsyncMock:
    mock = AsyncMock()
    mock.run_read.side_effect = [
        [
            {
                "change": {
                    "id": "ch_1",
                    "org_id": 1,
                    "type": "change",
                    "primary_owner": "user_1",
                    "audit_chain_id": "chain_1",
                    "payload": {"primary_owner": "user_1"},
                }
            }
        ],
        [{"atom": {"payload": snapshot_payload_dict}}],
    ]
    return mock
