"""Checks 2f + 2g — chain_hash present + PII gate runs on every Ask.

Plan §8 acceptance criteria:

* ``Every Brain-fed feature returns a BrainContextBundle envelope ...
  chain_hash stamped.`` We assert ``POST /v1/brain/ask`` always
  produces a ``chain_hash`` key (non-null when the underlying brain
  call returned a hash; ``None`` is acceptable when Brain is
  unreachable but the field must be present).
* ``Every POST /v1/brain/ask answer + Slack /ask-brain answer +
  compliance evidence response passes through the PII gate.``

We exercise ``ask_brain`` directly with a stubbed Brain client that
returns a payload carrying a fake OpenAI key + a chain hash. The
bridge layer is the chokepoint shared by the FastAPI route, the
Slack ``_call_brain_ask`` helper, and the MCP gateway tool, so if
the gate runs here it runs everywhere.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest


# ---------------------------------------------------------------------------
# Stub Brain bridge client so we can run ask_brain in offline mode.
# ---------------------------------------------------------------------------


class _StubClient:
    def __init__(self, search_payload: dict[str, Any], context_payload: dict[str, Any]) -> None:
        self.search_payload = search_payload
        self.context_payload = context_payload
        self.calls: list[dict] = []

    async def post(self, path, body=None, *, jwt=None, timeout_s=None):
        self.calls.append({"path": path, "body": body, "jwt": jwt})
        if path.endswith("/v1/search"):
            return self.search_payload
        if path.endswith("/v1/context"):
            return self.context_payload
        if path.endswith("/v1/compliance/ask"):
            return self.context_payload
        return {}

    async def get(self, *_, **__):
        return None


@pytest.fixture
def enable_ask(monkeypatch):
    pytest.importorskip("services")
    # See note in test_brain_flags_chaos: the ``flags`` attribute on the
    # package is the Flags *instance*, not the submodule. Use importlib
    # + sys.modules to grab the module reliably.
    import importlib
    import sys as _sys

    importlib.import_module("services.brain_bridge.flags")
    flags_mod = _sys.modules["services.brain_bridge.flags"]

    on = replace(flags_mod.flags, enabled=True, ask=True, nl_query=True, compliance=True)
    monkeypatch.setattr(flags_mod, "flags", on)
    from services.brain_bridge import integrations as int_mod
    monkeypatch.setattr(int_mod, "flags", on)
    return on


@pytest.fixture
def stub_brain(monkeypatch):
    pytest.importorskip("services")
    from services.brain_bridge import integrations as int_mod

    search_payload = {
        "items": [
            {
                "atom_id": "atm_1",
                "type": "discussion",
                "summary": "found something",
                "score": 0.9,
                "payload": {"url": "https://example.com"},
            }
        ],
        "chain_hash": "abc123def456",
    }
    context_payload = {
        "items": [],
        "extras": {
            "answer_markdown": (
                "Verdict: ship. (raw sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567 inside)"
            ),
            "citations": [
                {
                    "atom_id": "atm_2",
                    "headline": "tip: Bearer abcdef0123456789abcdef0123456789 must rotate",
                    "type": "decision",
                    "confidence": 0.7,
                    "url": "https://example.com/2",
                }
            ],
        },
        "chain_hash": "deadbeefcafebabe",
    }
    client = _StubClient(search_payload, context_payload)

    def _fake_client():
        return client

    monkeypatch.setattr(int_mod, "bridge_brain_api", _fake_client)
    # Also stub the bridge_brain_api call inside compliance_ask path.
    return client


# ---------------------------------------------------------------------------
# Check 2f — chain_hash field on every ask envelope.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ask_brain_search_path_returns_chain_hash_field(
    enable_ask, stub_brain
) -> None:
    pytest.importorskip("services")
    from services.brain_bridge import ask_brain

    envelope = await ask_brain(
        org_id=1, question="anything generic without router keywords"
    )
    assert envelope is not None
    assert "chain_hash" in envelope, "ask response missing chain_hash key"


@pytest.mark.asyncio
async def test_ask_brain_strategy_path_propagates_chain_hash(
    enable_ask, stub_brain
) -> None:
    pytest.importorskip("services")
    from services.brain_bridge import ask_brain

    # A strategy intent — "ship now" → ship_now strategy, hits /v1/context.
    envelope = await ask_brain(org_id=1, question="can I ship now?")
    assert envelope is not None
    assert envelope["chain_hash"] == "deadbeefcafebabe"


# ---------------------------------------------------------------------------
# Check 2g — PII gate scrubs secret-shaped strings from answer + citations.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ask_brain_pii_gate_scrubs_openai_key_from_answer(
    enable_ask, stub_brain
) -> None:
    pytest.importorskip("services")
    from services.brain_bridge import ask_brain

    envelope = await ask_brain(org_id=1, question="can I ship now?")
    assert envelope is not None
    # OpenAI key shape is redacted.
    assert "sk-ABCDEFGH" not in envelope["answer"]
    assert "<OPENAI_KEY_REDACTED>" in envelope["answer"]


@pytest.mark.asyncio
async def test_ask_brain_pii_gate_scrubs_bearer_token_from_citation(
    enable_ask, stub_brain
) -> None:
    pytest.importorskip("services")
    from services.brain_bridge import ask_brain

    envelope = await ask_brain(org_id=1, question="can I ship now?")
    assert envelope is not None
    citations = envelope.get("citations") or []
    assert citations
    raw_headlines = " ".join(str(c.get("headline") or "") for c in citations)
    assert "Bearer abcdef" not in raw_headlines
    assert "<BEARER_REDACTED>" in raw_headlines


# ---------------------------------------------------------------------------
# PII helper unit tests — exercise the layer directly so we have a unit
# signal independent of the bridge wiring.
# ---------------------------------------------------------------------------


def test_pii_redact_text_handles_each_secret_pattern() -> None:
    pytest.importorskip("services")
    from services.brain_bridge.pii_safety import redact_text

    patterns = {
        "Bearer abcdef0123456789abcdef0123456789": "<BEARER_REDACTED>",
        "AKIAABCDEFGHIJKL1234": "<AWS_KEY_REDACTED>",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789": "<GH_TOKEN_REDACTED>",
        "sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567": "<OPENAI_KEY_REDACTED>",
        "-----BEGIN RSA PRIVATE KEY-----": "<PRIVATE_KEY_REDACTED>",
    }
    for raw, expected_marker in patterns.items():
        out, hits = redact_text(raw)
        assert hits >= 1, f"no redaction for: {raw}"
        assert expected_marker in out, f"missing marker for: {raw}"


def test_pii_redact_payload_recurses_into_lists_and_dicts() -> None:
    pytest.importorskip("services")
    from services.brain_bridge.pii_safety import redact_payload

    payload = {
        "citations": [
            {"headline": "Bearer abcdef0123456789abcdef0123456789 found"},
            {"summary": "clean"},
        ],
        "answer": "sk-ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567",
    }
    out, hits = redact_payload(payload)
    assert hits >= 2
    assert "<BEARER_REDACTED>" in out["citations"][0]["headline"]
    assert "<OPENAI_KEY_REDACTED>" in out["answer"]
    # Untouched entry stays exactly the same.
    assert out["citations"][1]["summary"] == "clean"
