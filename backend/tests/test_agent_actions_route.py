from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.v1.routes import agent_actions as agent_actions_routes


@pytest.mark.asyncio
async def test_agent_actions_route_filters_and_preserves_items(monkeypatch):
    monkeypatch.setattr(agent_actions_routes, "_brain_flags", SimpleNamespace(provenance=True))
    captured = {}

    async def fetch_agent_actions(**kwargs):
        captured.update(kwargs)
        return {
            "items": [{"change_id": "chg-1", "agents": [{"agent_id": "cursor"}]}],
            "count": 1,
            "since": "90d",
            "chain_hash": "actions-chain",
        }

    monkeypatch.setattr(agent_actions_routes, "fetch_agent_actions", fetch_agent_actions)

    response = await agent_actions_routes.list_agent_actions(
        since="90d",
        human_review=False,
        limit=25,
        org_id=42,
        user={"raw_token": "token"},
        _ctx=None,
    )

    assert captured["org_id"] == 42
    assert captured["human_review"] is False
    assert captured["limit"] == 25
    assert response.items[0]["agents"][0]["agent_id"] == "cursor"
    assert response.chain_hash == "actions-chain"
