"""Tests for the platform-side governance change-view proxy routes.

These cover the contract that the new dashboard widgets and the rebuilt
brainClient rely on:

* ``/v1/governance/changes/recent`` reduces Brain's change atoms down to the
  small projection the PR picker needs.
* Brain transport errors collapse to a friendly ``enabled: false`` envelope
  instead of leaking a 503.
* The route requires ``governance:read`` (verified indirectly via the
  signature; we just call the handler with ``_ctx=None``).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import Response

from api.v1.routes import governance_changes as routes


@pytest.mark.asyncio
async def test_recent_changes_reduces_to_pr_picker_shape(monkeypatch):
    monkeypatch.setattr(routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_fetch_changes(**kwargs):
        assert kwargs["org_id"] == 42
        assert kwargs["limit"] == 5
        return {
            "items": [
                {
                    "id": "chg-001234ABCDEF",
                    "payload": {
                        "title": "Fix HMAC-SHA1 fallback",
                        "pr_number": 188,
                        "repo_name": "cognitivtrust/platform",
                        "status": "reviewing",
                        "last_event_at": "2026-05-21T11:00:00Z",
                    },
                },
                {
                    "id": "chg-002",
                    "payload": {
                        "title": None,
                        "repo_name": "infra",
                        "status": "deployed",
                    },
                },
            ],
            "count": 2,
        }

    monkeypatch.setattr(routes, "fetch_changes", fake_fetch_changes)

    response = Response()
    payload = await routes.list_recent_changes(
        response=response,
        limit=5,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )

    assert payload["enabled"] is True
    assert payload["count"] == 2
    first, second = payload["items"]
    # Normalised shape: must expose change_id + short_id + display_title +
    # back-compat title + a derived PR URL when repo + pr_number are present.
    assert first["change_id"] == "chg-001234ABCDEF"
    assert first["short_id"] == "ABCDEF"
    assert first["display_title"] == "Fix HMAC-SHA1 fallback"
    assert first["title"] == "Fix HMAC-SHA1 fallback"  # back-compat
    assert first["pr_number"] == 188
    assert first["repo_name"] == "cognitivtrust/platform"
    assert first["status"] == "reviewing"
    assert first["last_event_at"] == "2026-05-21T11:00:00Z"
    assert first["updated_at"] == "2026-05-21T11:00:00Z"  # back-compat
    assert first["url"] == "https://github.com/cognitivtrust/platform/pull/188"
    # Fallback path: title missing → "(untitled)", pr_number missing → None,
    # updated_at missing → None, url is None (no PR number).
    assert second["change_id"] == "chg-002"
    assert second["short_id"] == "hg-002"
    assert second["display_title"] == "(untitled)"
    assert second["title"] == "(untitled)"
    assert second["pr_number"] is None
    assert second["updated_at"] is None
    assert second["url"] is None
    # Caching contract mirrors compliance endpoints.
    assert "max-age=15" in response.headers["Cache-Control"]


@pytest.mark.asyncio
async def test_list_changes_returns_normalised_shape(monkeypatch):
    monkeypatch.setattr(routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_fetch_changes(**_kwargs):
        return {
            "items": [
                {
                    "id": "chg_01KS2TJKBW5MBDHW5YEG3M2PTA",
                    "payload": {
                        "title": "test: verify webhook pipeline delivers events to Brain",
                        "pr_number": 42,
                        "repo_name": "cognitivtrust/platform",
                        "branch": "feature/webhook",
                        "status": "reviewing",
                        "readiness_band": "warn",
                        "readiness_score": 0.62,
                        "risk_count": 1,
                        "decision_count": 2,
                        "primary_owner": "alice@example.com",
                        "last_event_at": "2026-05-21T18:55:00Z",
                    },
                },
            ],
            "next_cursor": None,
        }

    monkeypatch.setattr(routes, "fetch_changes", fake_fetch_changes)

    response = Response()
    payload = await routes.list_governance_changes(
        response=response,
        status_filter=None,
        limit=50,
        offset=0,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is True
    item = payload["items"][0]
    # The list route uses the same normaliser as /recent, so the rich shape
    # must be present here too (avoids the frontend rendering raw atoms).
    assert item["change_id"] == "chg_01KS2TJKBW5MBDHW5YEG3M2PTA"
    assert item["short_id"] == "chg_01KS2TJKBW5MBDHW5YEG3M2PTA"[-6:]
    assert len(item["short_id"]) == 6
    assert item["display_title"] == "test: verify webhook pipeline delivers events to Brain"
    assert item["pr_number"] == 42
    assert item["branch"] == "feature/webhook"
    assert item["owner"] == "alice@example.com"
    assert item["readiness_band"] == "warn"
    assert item["readiness_score"] == pytest.approx(0.62)
    assert item["risk_count"] == 1
    assert item["decision_count"] == 2
    assert item["last_event_at"] == "2026-05-21T18:55:00Z"
    assert item["url"] == "https://github.com/cognitivtrust/platform/pull/42"


@pytest.mark.asyncio
async def test_recent_changes_brain_outage_returns_disabled_envelope(monkeypatch):
    monkeypatch.setattr(routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_fetch_changes(**_kwargs):
        return None

    monkeypatch.setattr(routes, "fetch_changes", fake_fetch_changes)

    response = Response()
    payload = await routes.list_recent_changes(
        response=response,
        limit=20,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload == {
        "enabled": False,
        "message": "Governance change view is not enabled for this environment.",
    }


@pytest.mark.asyncio
async def test_changes_list_offset_is_respected(monkeypatch):
    monkeypatch.setattr(routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_fetch_changes(**_kwargs):
        return {"items": [{"id": f"chg-{i}"} for i in range(5)], "next_cursor": None}

    monkeypatch.setattr(routes, "fetch_changes", fake_fetch_changes)

    response = Response()
    payload = await routes.list_governance_changes(
        response=response,
        status_filter=None,
        limit=5,
        offset=2,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert payload["enabled"] is True
    # The list endpoint now exposes the normalised projection (see
    # ``test_list_changes_returns_normalised_shape``), so we check the
    # stable ``change_id`` field instead of the raw Brain ``id``.
    assert [it["change_id"] for it in payload["items"]] == ["chg-2", "chg-3", "chg-4"]


@pytest.mark.asyncio
async def test_change_timeline_and_graph_wrap_brain_payload(monkeypatch):
    monkeypatch.setattr(routes, "_brain_flags", SimpleNamespace(provenance=True))

    async def fake_timeline(**kwargs):
        assert kwargs["change_id"] == "chg-7"
        return {"events": [{"type": "decision"}]}

    async def fake_graph(**kwargs):
        assert kwargs["limit"] == 50
        return {"nodes": [{"id": "n1"}], "edges": []}

    monkeypatch.setattr(routes, "fetch_change_timeline", fake_timeline)
    monkeypatch.setattr(routes, "fetch_change_graph", fake_graph)

    response = Response()
    timeline = await routes.get_governance_change_timeline(
        response=response,
        change_id="chg-7",
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    graph = await routes.get_governance_change_graph(
        response=response,
        change_id="chg-7",
        limit=50,
        org_id=42,
        user={"raw_token": "tok"},
        _ctx=None,
    )
    assert timeline == {"enabled": True, "events": [{"type": "decision"}]}
    assert graph == {"enabled": True, "nodes": [{"id": "n1"}], "edges": []}
