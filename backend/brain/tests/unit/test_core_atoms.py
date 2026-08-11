"""Unit tests for brain_core atom validation."""

from __future__ import annotations

import pytest


def test_change_atom_round_trip() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms import ChangeAtom

    atom = ChangeAtom(
        id="chg_8a2f",
        org_id=1,
        type="change",
        schema_version="1",
        change_id="chg_8a2f",
        change_id_confidence=1.0,
        source_system="secure_intent",
        detection_method="deterministic",
        confidence=1.0,
        payload={
            "title": "demo",
            "primary_owner": "alice",
            "status": "reviewing",
            "readiness_score": 70,
            "readiness_band": "warn",
            "readiness_components": {
                "plan_check": 0.9,
                "risk": 0.4,
                "human_review": 0.5,
                "precedent": 0.85,
            },
            "decision_count": 1,
            "risk_count": 1,
            "verification_count": 0,
        },
    )
    serialized = atom.model_dump()
    assert serialized["id"] == "chg_8a2f"
    assert serialized["payload"]["readiness_band"] == "warn"


def test_atom_org_id_required() -> None:
    pytest.importorskip("brain_core")
    from brain_core.atoms import CodeAtom
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        CodeAtom(
            id="x",
            type="code",
            schema_version="1",
            source_system="git",
            detection_method="git_diff",
            confidence=1.0,
            payload={"path": "foo.py"},
        )  # type: ignore[call-arg]


def test_readiness_snapshot_atom_accepts_typed_payload_model() -> None:
    pytest.importorskip("brain_core")
    from datetime import UTC, datetime

    from brain_core.atoms.readiness import ReadinessSnapshotAtom, ReadinessSnapshotPayload

    now = datetime(2026, 5, 19, 9, 30, 0, tzinfo=UTC)
    payload = ReadinessSnapshotPayload(
        score=80,
        score_unit=0.8,
        band="ready",
        confidence=0.9,
        components={
            "plan_check": 1.0,
            "ci": 0.8,
            "risk": 0.9,
            "human_review": 0.8,
            "precedent": 0.85,
            "rollback": 0.9,
            "antipattern": 0.95,
            "service_crit": 0.7,
            "agent_track": 1.0,
        },
        weights={
            "plan_check": 0.16,
            "ci": 0.13,
            "risk": 0.12,
            "human_review": 0.10,
            "precedent": 0.12,
            "rollback": 0.08,
            "antipattern": 0.08,
            "service_crit": 0.09,
            "agent_track": 0.12,
        },
        weights_version="prs_v2",
        sample_sizes={"n_plan_checks": 1},
        freshness={"plan_check": 1.0},
        presence={
            "plan_check": True,
            "ci": True,
            "risk": True,
            "human_review": True,
            "precedent": True,
            "rollback": True,
            "antipattern": True,
            "service_crit": True,
            "agent_track": True,
        },
        computed_at=now,
        snapshot_atom_id="snap_1",
    )

    atom = ReadinessSnapshotAtom(
        id="snap_1",
        org_id=1,
        change_id="chg_1",
        change_id_confidence=1.0,
        schema_version="atom.v1",
        source_system="change_edge_linker",
        detection_method="deterministic",
        confidence=0.9,
        event_time=now,
        ingest_time=now,
        valid_from=now,
        evidence="80/100 ready",
        payload=payload,
    )

    assert atom.payload.score == 80
