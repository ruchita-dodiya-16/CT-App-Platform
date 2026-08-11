"""Unit tests for EdgeContract org_id validation + EdgeType enum."""

from __future__ import annotations

import pytest


def test_edge_contract_requires_matching_org_ids() -> None:
    pytest.importorskip("brain_core")
    from brain_core.edges import EdgeContract, EdgeType

    with pytest.raises(ValueError):
        EdgeContract(
            type=EdgeType.HAS_DECISION,
            from_id="a",
            to_id="b",
            from_org_id=1,
            to_org_id=2,
            event_time=1,
            confidence=0.9,
            source_system="test",
        )


def test_edge_type_enum_complete() -> None:
    pytest.importorskip("brain_core")
    from brain_core.edges import EdgeType

    required = {
        "HAS_INTENT",
        "HAS_DECISION",
        "HAS_PLAN_CHECK",
        "HAS_REVIEW",
        "ADDRESSES",
        "INTRODUCES_RISK",
        "VERIFIES_AGAINST",
        "PRODUCED_BY_AGENT",
        "CAUSED_INCIDENT",
        "RATED_BY",
        "HAS_VERIFICATION",
        "CITES_POLICY",
        "CITES_RISK",
        "CALLS",
        "IMPORTS",
        "DEFINES",
        "DETECTED_IN",
        "MAPS_TO",
        "OWNED_BY",
        "APPLIES_TO",
        "RATES",
        "REPLACED_BY",
    }
    actual = {e.name for e in EdgeType}
    missing = required - actual
    assert not missing, f"missing edge types: {missing}"
