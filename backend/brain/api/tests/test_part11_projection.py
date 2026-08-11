"""21 CFR Part 11 JSON projection."""

from __future__ import annotations

from datetime import UTC, datetime

from brain_api.routes.readiness import _project_part11, _response_from_payload
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from linkers.readiness_scorer import DEFAULT_WEIGHTS


def test_part11_evidence_packet_has_all_eight_artefacts() -> None:
    payload = ReadinessSnapshotPayload(
        score=85,
        score_unit=0.85,
        band="ready",
        confidence=0.9,
        components=dict.fromkeys(DEFAULT_WEIGHTS, 0.85),
        weights=dict(DEFAULT_WEIGHTS),
        weights_version="prs_v2",
        sample_sizes=dict.fromkeys(DEFAULT_WEIGHTS, 1),
        freshness=dict.fromkeys(DEFAULT_WEIGHTS, 1.0),
        presence=dict.fromkeys(DEFAULT_WEIGHTS, True),
        evidence_atom_ids=["atm_ev"],
        computed_at=datetime.now(UTC),
        snapshot_atom_id="atm_1",
    )
    response = _response_from_payload(change_id="ch_1", org_id=1, payload=payload)
    change = {
        "payload": {"primary_owner": "user_1"},
        "audit_chain_id": "chain_1",
        "primary_owner": "user_1",
    }
    data = _project_part11(response, change)
    assert data["author_identity"] == "user_1"
    assert data["tamper_evident_audit"] == "chain_1"
    for key in (
        "basis_for_change",
        "evidence_of_review",
        "risk_assessment",
        "policy_conformance",
        "decision_record",
        "reproducibility",
    ):
        assert key in data
