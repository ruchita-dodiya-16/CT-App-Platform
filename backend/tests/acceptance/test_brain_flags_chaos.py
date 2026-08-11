"""Check 2e — BRAIN_* flag-off chaos test.

Plan §8 acceptance criterion: ``Flipping any BRAIN_* flag off
degrades the consuming feature to its pre-Brain shape without
errors``. We flip each named flag off, call the bridge function that
the corresponding route would invoke, and assert it returns the soft
``None`` / disabled envelope (never raises into the route handler).

The Platform-side route then translates ``None`` to a structured 503
``feature_disabled`` envelope or its legacy fallback — verified by
the per-route tests under ``backend/tests/test_brain_sdlc_moat.py``.

This file checks the bridge layer, which is the chokepoint every
flag-gated path runs through. If the bridge swallows correctly,
every consumer degrades correctly.
"""

from __future__ import annotations

from dataclasses import replace

import pytest


# Map: flag name → (bridge async callable, kwargs)
def _build_calls():
    pytest.importorskip("services")
    import asyncio

    from services.brain_bridge import (
        ask_brain,
        compliance_evidence,
        enrich_governance_response,
        fetch_change,
        fetch_provenance,
        pr_review_bundle,
        request_phase3_baseline,
        verify_agent_action,
        verify_audit_chain,
    )

    return [
        ("BRAIN_IDE_GUIDANCE", "ide_guidance", lambda: enrich_governance_response(
            org_id=1, change_id=None, files=[], query="x"
        )),
        ("BRAIN_PR_ANALYSIS", "pr_analysis", lambda: pr_review_bundle(
            org_id=1, pr_id="42", change_id=None, files=[]
        )),
        ("BRAIN_VERIFY_AGENT", "verify_agent", lambda: verify_agent_action(
            org_id=1, change_id="chg_x", agent={}, proposed_action={}
        )),
        ("BRAIN_PHASE3", "phase3", lambda: request_phase3_baseline(
            org_id=1, project_id="p1", version="1"
        )),
        ("BRAIN_PROVENANCE", "provenance", lambda: fetch_change(
            org_id=1, change_id="chg_x"
        )),
        ("BRAIN_PROVENANCE_FETCH", "provenance", lambda: fetch_provenance(
            org_id=1, change_id="chg_x"
        )),
        ("BRAIN_COMPLIANCE", "compliance", lambda: compliance_evidence(
            org_id=1, framework="soc2", scope=None, period="2026-Q2"
        )),
        ("BRAIN_COMPLIANCE_VERIFY", "compliance", lambda: verify_audit_chain(
            org_id=1
        )),
        # BRAIN_ASK is gated separately — disabled = None envelope.
        ("BRAIN_ASK", "ask", lambda: ask_brain(
            org_id=1, question="who owns auth?"
        )),
    ]


@pytest.fixture
def all_off_flags(monkeypatch):
    """Patch the bridge flag object so every flag is False."""
    pytest.importorskip("services")
    # ``services.brain_bridge.__init__`` re-exports the Flags *instance*
    # under the name ``flags``, which Python then writes onto the
    # parent package, shadowing the submodule attribute. ``importlib``
    # bypasses that by going straight to ``sys.modules``.
    import importlib
    import sys as _sys

    importlib.import_module("services.brain_bridge.flags")
    flags_mod = _sys.modules["services.brain_bridge.flags"]

    # Build a frozen dataclass copy with every bool field flipped off.
    all_off = replace(
        flags_mod.flags,
        enabled=False,
        pr_analysis=False,
        ide_guidance=False,
        phase3=False,
        governance=False,
        slack=False,
        change_view=False,
        verify_agent=False,
        compliance=False,
        provenance=False,
        nl_query=False,
        ask=False,
        slack_backfill=False,
        slack_reactions=False,
        proactive=False,
        proactive_threat_critical=False,
        proactive_incident_channel=False,
        proactive_change_blocked=False,
        proactive_ticket_p0=False,
        proactive_commitment_expiry=False,
        proactive_policy_updated=False,
        proactive_meeting_override=False,
    )
    monkeypatch.setattr(flags_mod, "flags", all_off)
    # Also patch within integrations + fork_emit modules that captured
    # the flags object at import time.
    from services.brain_bridge import fork_emit as fe_mod
    from services.brain_bridge import integrations as int_mod
    monkeypatch.setattr(int_mod, "flags", all_off)
    monkeypatch.setattr(fe_mod, "flags", all_off)
    return all_off


@pytest.mark.asyncio
async def test_every_bridge_call_returns_none_when_flag_off(all_off_flags) -> None:
    """Every gated bridge function returns None (soft-disabled) without raising."""
    cases = _build_calls()
    failed: list[str] = []
    for label, flag_attr, fn in cases:
        try:
            result = await fn()
        except Exception as exc:  # pragma: no cover — must never raise
            failed.append(f"{label}: raised {type(exc).__name__}: {exc}")
            continue
        if result is not None:
            failed.append(f"{label}: returned {result!r} (expected None)")
    assert not failed, "\n".join(failed)


def test_fork_emit_helpers_noop_when_master_flag_off(all_off_flags) -> None:
    """All ``fork_emit_*`` raw helpers no-op when ``BRAIN_ENABLED`` is off."""
    pytest.importorskip("services")
    from services.brain_bridge import (
        fork_emit_governance_verdict,
        fork_emit_pa_atoms,
        fork_emit_raw_chat,
        fork_emit_raw_cloud_audit,
        fork_emit_raw_customer,
        fork_emit_raw_docs,
        fork_emit_raw_git,
        fork_emit_raw_ide,
        fork_emit_raw_infra,
        fork_emit_raw_runtime,
        fork_emit_raw_scan,
        fork_emit_raw_ticket,
    )

    # None of these should raise — they just no-op when flags are off.
    fork_emit_raw_git({"org_id": 1, "kind": "noop"})
    fork_emit_raw_ide({"org_id": 1, "kind": "noop"})
    fork_emit_raw_chat({"org_id": 1, "kind": "noop"})
    fork_emit_raw_ticket({"org_id": 1, "kind": "noop"})
    fork_emit_raw_runtime({"org_id": 1, "kind": "noop"})
    fork_emit_raw_scan({"org_id": 1, "kind": "noop"})
    fork_emit_raw_docs({"org_id": 1, "kind": "noop"})
    fork_emit_raw_customer({"org_id": 1, "kind": "noop"})
    fork_emit_raw_cloud_audit({"org_id": 1, "kind": "noop"})
    fork_emit_raw_infra({"org_id": 1, "kind": "noop"})
    fork_emit_pa_atoms({"org_id": 1, "kind": "noop"})
    fork_emit_governance_verdict({"org_id": 1, "kind": "noop"})


@pytest.mark.asyncio
async def test_ask_brain_returns_none_when_ask_flag_off(all_off_flags) -> None:
    pytest.importorskip("services")
    from services.brain_bridge import ask_brain

    result = await ask_brain(org_id=1, question="ship now?")
    assert result is None
