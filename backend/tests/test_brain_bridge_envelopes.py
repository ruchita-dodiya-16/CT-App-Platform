"""Tests for the brain_bridge envelope contract added in this iteration.

These cover the disambiguation between "Brain is offline" (return ``None``
so callers fall back to the disabled envelope) and "Brain responded with a
4xx" (return an empty items dict so callers can render an *enabled but
awaiting-data* empty state).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from services.brain_bridge import integrations as bridge


class _StubClient:
    """Minimal stand-in for BrainBridgeClient.get with a programmable result."""

    def __init__(self, payload):
        self._payload = payload
        self.calls: list[dict] = []

    async def get(self, path, params=None, *, jwt=None, return_error=False):
        self.calls.append(
            {"path": path, "params": dict(params or {}), "jwt": jwt, "return_error": return_error}
        )
        # The tests only assert on the envelope contract, so we honour the
        # `return_error` flag only when the stub payload is the disambiguated
        # error shape — everything else is returned as-is.
        if return_error and isinstance(self._payload, dict) and self._payload.get("_brain_error"):
            return self._payload
        if isinstance(self._payload, dict) and self._payload.get("_brain_error") and not return_error:
            return None
        return self._payload


@pytest.fixture(autouse=True)
def _enable_provenance(monkeypatch):
    # ``bridge.flags`` is a frozen dataclass, so we replace the whole object
    # in the integrations module rather than mutating a field.
    monkeypatch.setattr(bridge, "flags", SimpleNamespace(provenance=True))


@pytest.mark.asyncio
async def test_fetch_agent_actions_4xx_collapses_to_empty(monkeypatch):
    stub = _StubClient({"_brain_error": True, "_status": 422, "_body": None})
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.fetch_agent_actions(org_id=3, since="30d", limit=10)
    assert result == {"items": [], "count": 0, "since": None}
    # And we asked for the disambiguated envelope.
    assert stub.calls[0]["return_error"] is True


@pytest.mark.asyncio
async def test_fetch_agent_actions_5xx_returns_none(monkeypatch):
    stub = _StubClient({"_brain_error": True, "_status": 503, "_body": None})
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.fetch_agent_actions(org_id=3, since="30d", limit=10)
    assert result is None


@pytest.mark.asyncio
async def test_fetch_agent_actions_passthrough_empty_items(monkeypatch):
    stub = _StubClient({"items": [], "count": 0, "since": "30d"})
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.fetch_agent_actions(org_id=3, since="30d", limit=10)
    assert result == {"items": [], "count": 0, "since": "30d"}


@pytest.mark.asyncio
async def test_fetch_changes_4xx_collapses_to_empty_list(monkeypatch):
    stub = _StubClient({"_brain_error": True, "_status": 401, "_body": None})
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.fetch_changes(org_id=3, limit=20)
    assert result == {"items": [], "count": 0, "next_cursor": None}


@pytest.mark.asyncio
async def test_fetch_changes_passthrough_payload(monkeypatch):
    stub = _StubClient({"items": [{"id": "chg-1"}], "next_cursor": None, "count": 1})
    monkeypatch.setattr(bridge, "bridge_brain_api", lambda: stub)

    result = await bridge.fetch_changes(org_id=3, limit=20)
    assert result["items"] == [{"id": "chg-1"}]


@pytest.mark.asyncio
async def test_client_get_return_error_envelope_shape():
    """Verify BrainBridgeClient.get(return_error=True) wraps 4xx responses."""
    from services.brain_bridge.client import BrainBridgeClient

    client = BrainBridgeClient(base_url="http://brain-api:8080")
    fake_response = SimpleNamespace(
        status_code=422,
        json=lambda: {"detail": "claims required"},
    )
    client._client = SimpleNamespace(get=AsyncMock(return_value=fake_response))  # type: ignore[attr-defined]

    out = await client.get("/v1/agent-actions", return_error=True)
    assert out == {"_status": 422, "_brain_error": True, "_body": {"detail": "claims required"}}

    # Default behaviour (back-compat): 4xx still collapses to None.
    out_default = await client.get("/v1/agent-actions")
    assert out_default is None
