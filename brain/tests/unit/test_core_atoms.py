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
        detection_method="minted",
        confidence=1.0,
        payload={
            "title": "demo",
            "primary_owner": "alice",
            "status": "in_review",
            "readiness_score": 0.7,
            "readiness_band": "amber",
            "components": {
                "plan_check_pass_rate": 0.9,
                "risk_score": 0.4,
                "human_review_coverage": 0.5,
                "precedent_safety": 0.85,
            },
            "denormalized_counts": {
                "decisions": 1,
                "reviews": 0,
                "risks": 1,
                "verifications": 0,
            },
        },
    )
    serialized = atom.model_dump()
    assert serialized["id"] == "chg_8a2f"
    assert serialized["payload"]["readiness_band"] == "amber"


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
