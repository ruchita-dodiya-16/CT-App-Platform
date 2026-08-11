"""Unit tests for the ``ask_brain`` bridge function (plan §4.7).

Covers:

* disabled-flag short-circuit
* allowlist + zero scopes → soft "no repos" envelope
* repo_scopes filter drops out-of-scope citations
* PII redaction is applied to ``answer`` + ``citations``
* fallback_path is appended on Brain errors
* explain=True returns the explain payload
"""

from __future__ import annotations

import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _patch_flags(*, ask: bool = True):
    """Return a context-manager-friendly patch for the bridge flags singleton.

    We patch both reading sites: the module-level ``flags`` in
    ``services.brain_bridge.integrations`` (used by ``ask_brain``) and
    the ``flags`` re-export in ``services.brain_bridge.__init__``.
    """
    fake = SimpleNamespace(
        enabled=True,
        ask=ask,
        ask_default_strategy="auto",
        ask_rate_limit_per_min_per_org=60,
        slack=True,
        governance=True,
    )
    return patch("services.brain_bridge.integrations.flags", fake)


@pytest.mark.asyncio
async def test_ask_brain_returns_none_when_flag_off():
    from services.brain_bridge import integrations

    with _patch_flags(ask=False):
        res = await integrations.ask_brain(
            org_id=1, question="ship now?"
        )
    assert res is None


@pytest.mark.asyncio
async def test_ask_brain_allowlist_no_scopes_returns_soft_envelope():
    from services.brain_bridge import integrations

    with _patch_flags(ask=True):
        res = await integrations.ask_brain(
            org_id=1,
            question="anything",
            repo_scopes=[],
            repo_access_mode="allowlist",
        )
    assert res is not None
    assert res["enabled"] is False
    assert res["message"] == "no repos in scope"
    assert res["degraded"] is True
    assert res["citations"] == []


@pytest.mark.asyncio
async def test_ask_brain_brain_query_fallback_renders_answer():
    """Semantic-search fallback path returns citations + a rendered answer."""
    from services.brain_bridge import integrations

    fake_client = MagicMock()
    fake_client.post = AsyncMock(
        return_value={
            "items": [
                {
                    "atom_id": "a1",
                    "headline": "First match",
                    "url": "https://example/1",
                    "type": "decision",
                    "score": 0.9,
                },
                {
                    "atom_id": "a2",
                    "headline": "Second match",
                    "url": "https://example/2",
                    "score": 0.7,
                },
            ]
        }
    )
    with _patch_flags(ask=True), patch(
        "services.brain_bridge.integrations.bridge_brain_api",
        return_value=fake_client,
    ):
        res = await integrations.ask_brain(
            org_id=1, question="random free-text question with no keywords"
        )
    assert res is not None
    assert res["strategy_used"] == "brain_query"
    assert res["intent"] == "brain_query"
    assert len(res["citations"]) == 2
    assert "Brain search results" in res["answer"]


@pytest.mark.asyncio
async def test_ask_brain_repo_scope_filter_drops_out_of_scope():
    """When allowlist mode is active, only in-scope citations survive."""
    from services.brain_bridge import integrations

    fake_client = MagicMock()
    fake_client.post = AsyncMock(
        return_value={
            "extras": {
                "answer_markdown": "Ship verdict: ✅",
                "citations": [
                    {
                        "atom_id": "a1",
                        "headline": "in scope",
                        "repo": "Owner/AllowedRepo",
                    },
                    {
                        "atom_id": "a2",
                        "headline": "out of scope",
                        "repo": "owner/blocked",
                    },
                ],
            }
        }
    )
    with _patch_flags(ask=True), patch(
        "services.brain_bridge.integrations.bridge_brain_api",
        return_value=fake_client,
    ):
        res = await integrations.ask_brain(
            org_id=1,
            question="ship now?",
            repo_scopes=["owner/allowedrepo"],
            repo_access_mode="allowlist",
        )
    assert res is not None
    ids = {c["atom_id"] for c in res["citations"]}
    assert ids == {"a1"}  # repo comparison is case-insensitive
    assert res["strategy_used"] == "ship_now"


@pytest.mark.asyncio
async def test_ask_brain_pii_redactor_runs_on_answer():
    """Last-mile redactor masks tokens even if Brain returns them."""
    from services.brain_bridge import integrations

    sk = "sk-abcdefghijklmnopqrstuvwxyz12345"  # noqa: S105
    fake_client = MagicMock()
    fake_client.post = AsyncMock(
        return_value={"extras": {"answer_markdown": f"Use API key {sk}"}}
    )
    with _patch_flags(ask=True), patch(
        "services.brain_bridge.integrations.bridge_brain_api",
        return_value=fake_client,
    ):
        res = await integrations.ask_brain(org_id=1, question="ship now?")
    assert res is not None
    assert sk not in res["answer"]
    assert any("pii_redacted" in step for step in res["fallback_path"])


@pytest.mark.asyncio
async def test_ask_brain_degraded_on_brain_error():
    from services.brain_bridge import integrations

    fake_client = MagicMock()
    fake_client.post = AsyncMock(return_value=None)
    with _patch_flags(ask=True), patch(
        "services.brain_bridge.integrations.bridge_brain_api",
        return_value=fake_client,
    ):
        res = await integrations.ask_brain(org_id=1, question="ship now?")
    assert res is not None
    assert res["degraded"] is True
    assert any("unavailable" in step for step in res["fallback_path"])


@pytest.mark.asyncio
async def test_ask_brain_explain_returns_router_breakdown():
    from services.brain_bridge import integrations

    fake_client = MagicMock()
    fake_client.post = AsyncMock(return_value={"extras": {"answer_markdown": "ok"}})
    with _patch_flags(ask=True), patch(
        "services.brain_bridge.integrations.bridge_brain_api",
        return_value=fake_client,
    ):
        res = await integrations.ask_brain(
            org_id=1, question="ship now?", explain=True
        )
    assert res is not None
    assert res["explain"] is not None
    assert res["explain"]["router"]["strategy"] == "ship_now"


@pytest.mark.asyncio
async def test_ask_brain_intent_hint_overrides_router():
    """``intent_hint`` always wins — verifies the bridge passes it through."""
    from services.brain_bridge import integrations

    fake_client = MagicMock()
    fake_client.post = AsyncMock(return_value={"extras": {"answer_markdown": "x"}})
    with _patch_flags(ask=True), patch(
        "services.brain_bridge.integrations.bridge_brain_api",
        return_value=fake_client,
    ):
        res = await integrations.ask_brain(
            org_id=1,
            question="ship now?",
            intent_hint="design_history",
        )
    assert res is not None
    assert res["strategy_used"] == "design_history"
