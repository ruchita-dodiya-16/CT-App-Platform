from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.v1.routes import provenance as provenance_routes


@pytest.mark.asyncio
async def test_provenance_routes_forward_structured_brain_fields(monkeypatch):
    monkeypatch.setattr(provenance_routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fetch_provenance(**_kwargs):
        return {
            "change": {"id": "chg-1"},
            "provenance_atoms": [{"agent_id": "cursor"}],
            "context_consumed": [{"atom_id": "ctx-1"}],
            "policies_applied": [{"atom_id": "pol-1"}],
            "human_reviewers": [{"email": "reviewer@example.com"}],
            "author": "alice",
            "merged_by": "bob",
            "deployments": [{"environment": "production", "actor": "deploy-bot"}],
            "deployed_by": ["deploy-bot"],
            "chain_of_custody": {
                "author": "alice",
                "reviewers": ["reviewer@example.com"],
                "approvers": ["reviewer@example.com"],
                "merged_by": "bob",
                "deployed_by": ["deploy-bot"],
                "deployments": [{"environment": "production", "actor": "deploy-bot"}],
            },
            "triggered_by": [{"atom_id": "parent-1"}],
            "context_atom_ids": ["ctx-1"],
            "policy_ids_active": ["pol-1"],
            "precedent_change_ids": ["chg-0"],
            "chain_hash": "change-chain",
        }

    async def fetch_agent_lineage(**_kwargs):
        return {
            "items": [{"provenance": {"agent_id": "cursor"}}],
            "count": 1,
            "chain_hash": "agent-chain",
        }

    monkeypatch.setattr(provenance_routes, "fetch_provenance", fetch_provenance)
    monkeypatch.setattr(provenance_routes, "fetch_agent_lineage", fetch_agent_lineage)

    user = {"raw_token": "token"}
    change_response = await provenance_routes.get_change_provenance(
        "chg-1",
        explain=True,
        org_id=42,
        user=user,
        _ctx=None,
    )
    agent_response = await provenance_routes.get_agent_lineage(
        "cursor",
        since="90d",
        org_id=42,
        user=user,
        _ctx=None,
    )

    assert change_response.provenance_atoms[0]["agent_id"] == "cursor"
    assert change_response.context_atom_ids == ["ctx-1"]
    assert change_response.author == "alice"
    assert change_response.merged_by == "bob"
    assert change_response.deployments[0]["environment"] == "production"
    assert change_response.chain_of_custody["deployed_by"] == ["deploy-bot"]
    assert change_response.chain_hash == "change-chain"
    assert agent_response.items[0]["provenance"]["agent_id"] == "cursor"
    assert agent_response.chain_hash == "agent-chain"
