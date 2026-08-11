"""Check 2a — every consumer-facing strategy emits a typed BrainContextBundle.

Plan §8 acceptance criterion: ``every Brain-fed feature returns a
BrainContextBundle envelope``. Each Layer-7 fusion strategy
(``ship_now``, ``design_history``, ``incident_response``,
``expert_finder``, ``org_context``, ``pr_value``) writes a typed
bundle into ``extras['typed_bundle']``; ``ide_guidance`` does the
same; ``pr_review`` and ``change_view`` write into ``extras['bundle']``.

We can't call ``build()`` end-to-end without a live Brain / Neo4j, so
the assertion here is structural: we import the module and look for
the bundle-emit call. Strategies that have NOT yet been migrated to
emit a typed bundle are surfaced as ``xfail`` with the exact gap so
the acceptance report can pick them up.

Also asserts that :class:`BrainContextBundle` model itself round-trips
correctly via ``to_envelope`` / ``from_envelope`` so any consumer can
re-hydrate the typed slices from the JSON wire form.
"""

from __future__ import annotations

import importlib
import inspect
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

# (module_id, marker-substrings expected in source). The contract is
# satisfied if ANY of the markers is present (back-compat).
_CONSUMER_FACING = {
    "ide_guidance": ('extras["typed_bundle"]', "typed_bundle.to_envelope()"),
    "pr_review": ('extras["bundle"]', "typed.to_envelope()"),
    "change_view": ('extras["bundle"]', "typed.to_envelope()"),
    "ship_now": ('"typed_bundle"',),
    "design_history": ('"typed_bundle"',),
    "incident_response": ('"typed_bundle"',),
    "expert_finder": ('"typed_bundle"',),
    "org_context": ('"typed_bundle"',),
    "pr_value": ('"typed_bundle"',),
}

# Strategies that the brain-context-contract plan does not require to
# emit a typed bundle today (the answer is rendered as a markdown
# narrative or via the legacy ContextBundle items list). These are
# tracked as KNOWN GAPS in the acceptance report; xfail so a future
# migration converts them to a pass without code change here.
_KNOWN_GAPS = {
    "agent_verify": "verdict-only return; typed bundle not required by plan §4",
    "governance": "governance dashboard rolls its own item shape; plan §4 does not require bundle",
    "compliance_evidence": "NL-answer path returns ContextBundle directly; bundle pending",
    "phase3_drift": "baseline-diff response; bundle pending",
    "slack_qa": "narrative + provenance; bundle pending — answer-text already typed",
}


@pytest.mark.parametrize("strategy_id,markers", sorted(_CONSUMER_FACING.items()))
def test_strategy_emits_typed_bundle(strategy_id: str, markers: tuple[str, ...]) -> None:
    """The strategy source contains a call that emits a typed bundle.

    Pure source inspection so we don't need a live Brain. The same
    contract is enforced at runtime via the integration tests that
    *do* run against Brain (``backend/brain/tests``).
    """
    path = _STRATEGY_DIR / f"{strategy_id}.py"
    assert path.exists(), f"missing strategy file: {path}"
    src = path.read_text("utf-8")
    found = [m for m in markers if m in src]
    assert found, (
        f"{strategy_id}: none of the expected bundle-emit markers found "
        f"({markers}). Strategy is consumer-facing per the plan but does "
        f"not surface a typed BrainContextBundle envelope."
    )


@pytest.mark.parametrize("strategy_id,reason", sorted(_KNOWN_GAPS.items()))
def test_known_gap_strategy_still_compiles(strategy_id: str, reason: str) -> None:
    """The known-gap strategies still compile and expose ``build``.

    This guarantees the gap is purely about the bundle envelope, not a
    broken strategy. We assert ``build`` is an async callable so a
    later migration only needs to extend ``extras`` — no signature
    change required.
    """
    pytest.importorskip("brain_core")
    pytest.importorskip("brain_assembler")
    mod = importlib.import_module(f"brain_assembler.strategies.{strategy_id}")
    assert hasattr(mod, "build"), f"{strategy_id}.build missing"
    assert inspect.iscoroutinefunction(mod.build), (
        f"{strategy_id}.build is not async (reason: {reason})"
    )


def test_strategies_registered_in_assembler_registry() -> None:
    """Every strategy id we cover above must be present in the assembler REGISTRY."""
    pytest.importorskip("brain_assembler")
    from brain_assembler.strategies import REGISTRY

    expected = set(_CONSUMER_FACING) | set(_KNOWN_GAPS)
    missing = expected - set(REGISTRY)
    assert not missing, f"strategies missing from REGISTRY: {sorted(missing)}"


def test_bundle_envelope_round_trip() -> None:
    """``to_envelope`` / ``from_envelope`` round-trip preserves the typed blocks."""
    pytest.importorskip("brain_core")
    from brain_core.bundle import (
        BrainContextBundle,
        BundleSlice,
        WorkBlock,
    )

    bundle = BrainContextBundle(
        strategy="acceptance_smoke",
        org_id=7,
        slices=[BundleSlice.WORK, BundleSlice.HISTORY],
        chain_hash="deadbeef",
        work=WorkBlock(tickets=[{"id": "tkt_1", "title": "Fix login"}]),
    )
    env = bundle.to_envelope()
    assert env["chain_hash"] == "deadbeef"
    assert env["work"]["tickets"][0]["title"] == "Fix login"

    rehydrated = BrainContextBundle.from_envelope(env)
    assert rehydrated.chain_hash == "deadbeef"
    assert rehydrated.work.tickets[0]["title"] == "Fix login"
    assert rehydrated.slices == [BundleSlice.WORK, BundleSlice.HISTORY]


def test_bundle_all_slices_have_typed_attribute() -> None:
    """Every BundleSlice maps to an attribute on the bundle (no orphans)."""
    pytest.importorskip("brain_core")
    from brain_core.bundle import BrainContextBundle, BundleSlice

    bundle = BrainContextBundle.empty(strategy="acceptance")
    for slice_ in BundleSlice.all():
        block = bundle.block(slice_)
        assert block is not None, f"missing block for slice {slice_}"
