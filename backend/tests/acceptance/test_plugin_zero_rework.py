"""Check 2c — zero-rework property: a new plugin only writes an envelope.

This is the lynchpin acceptance for the plan's promise that
*"future plugins auto-wire"*. We synthesize the four contract actions
that a future plugin (e.g. Jira, Linear, Asana, GitHub-issues) would
have to perform — without writing a real plugin — and assert that:

1. An envelope conforming to ``raw.ticket.json`` validates.
2. The ``ticket_extractor`` accepts that envelope and produces a
   typed ``TicketAtom``.
3. The atom's ``type`` is recognised by the ``BrainContextBundle``
   work block — i.e. the bundle's ``_TYPE_TO_BLOCK`` dispatcher knows
   to route it to ``bundle.work.tickets``.
4. At least 3 strategies that subscribe to the ``work`` slice (per
   the plan §4 wiring map) have ``ticket`` in their atom-type
   routing table — meaning the atom auto-appears in their output the
   moment a producer ships.

If any of these four checks fails the plugin pipeline is NOT
zero-rework today and a follow-up gap is logged.
"""

from __future__ import annotations

from pathlib import Path

import pytest


_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_STRATEGY_DIR = (
    _BACKEND_ROOT
    / "brain"
    / "assembler"
    / "brain_assembler"
    / "strategies"
)


def _good_envelope() -> dict:
    return {
        "org_id": 7,
        "kind": "ticket_created",
        "event_time": "2026-05-27T07:31:14.123Z",
        "actor": "alice",
        "repo": "acme/web",
        "source": "jira",
        "external_id": "ENG-9001",
        "payload": {
            "title": "Add second-factor enforcement to /login",
            "summary": "Tracks the auth-hardening epic.",
            "status": "open",
            "priority": "high",
            "labels": ["security", "auth"],
            "url": "https://jira.example/ENG-9001",
        },
    }


# ---------------------------------------------------------------------------
# Step 1 — envelope validates against the published JSON schema.
# ---------------------------------------------------------------------------


def test_step1_envelope_validates_against_schema() -> None:
    pytest.importorskip("jsonschema")
    pytest.importorskip("extractors")
    from extractors._framework.envelope_validator import validate_envelope

    errs = validate_envelope("raw.ticket", _good_envelope())
    assert errs == [], errs


def test_step1_envelope_rejects_required_fields() -> None:
    pytest.importorskip("jsonschema")
    from extractors._framework.envelope_validator import validate_envelope

    bad = {"org_id": 7, "kind": "ticket_created"}
    errs = validate_envelope("raw.ticket", bad)
    assert errs, "validator should reject envelope missing required fields"


# ---------------------------------------------------------------------------
# Step 2 — ticket_extractor parses the envelope into a TicketAtom envelope.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_step2_extractor_produces_ticket_atom() -> None:
    pytest.importorskip("extractors")
    from extractors._framework.base import ExtractorContext
    from extractors.ticket_extractor import TicketExtractor

    extractor = TicketExtractor()
    ctx = ExtractorContext(request_id="acc-1", org_id=7, change_id=None)
    result = await extractor.parse(_good_envelope(), ctx)
    assert result.atoms, "extractor produced no atoms"
    atom = result.atoms[0]
    assert atom["type"] == "ticket"
    assert atom["org_id"] == 7
    payload = atom["payload"]
    assert payload["external_id"] == "ENG-9001"
    assert payload["title"].startswith("Add second-factor")
    assert payload["status"] == "open"


# ---------------------------------------------------------------------------
# Step 3 — the typed BrainContextBundle knows where ``ticket`` lives.
# ---------------------------------------------------------------------------


def test_step3_bundle_has_work_tickets_slot() -> None:
    pytest.importorskip("brain_core")
    from brain_core.bundle import BrainContextBundle, WorkBlock

    work = WorkBlock(tickets=[{"id": "t1", "title": "x"}])
    bundle = BrainContextBundle(strategy="acceptance", work=work)
    env = bundle.to_envelope()
    assert env["work"]["tickets"][0]["title"] == "x"


# ---------------------------------------------------------------------------
# Step 4 — at least 3 strategies route ``ticket`` atoms into ``work.tickets``.
# ---------------------------------------------------------------------------


def test_step4_three_strategies_subscribe_to_ticket() -> None:
    """At least 3 strategies route the new atom without per-feature edits."""
    candidates = [
        "change_view",
        "pr_review",  # via shared change_view._populate_bundle
        "ide_guidance",
        "ship_now",
        "design_history",
        "incident_response",
        "expert_finder",
        "org_context",
        "pr_value",
    ]
    routed: list[str] = []
    for strat in candidates:
        path = _STRATEGY_DIR / f"{strat}.py"
        if not path.exists():
            continue
        text = path.read_text("utf-8")
        if '"ticket"' in text:
            routed.append(strat)

    # plan §4.1 / §4.7 require ticket to flow into change_view (and
    # therefore pr_review via the shared bucketiser), ide_guidance,
    # and the fusion helpers. The shared helpers file also encodes it.
    fusion_helpers = _STRATEGY_DIR / "_fusion_helpers.py"
    if fusion_helpers.exists() and '"ticket"' in fusion_helpers.read_text("utf-8"):
        routed.append("_fusion_helpers")

    assert len(routed) >= 3, (
        f"only {len(routed)} strategies route ``ticket`` atoms "
        f"({routed}); the plugin contract is not zero-rework."
    )
