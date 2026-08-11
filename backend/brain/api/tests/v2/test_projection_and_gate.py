import pytest
from brain_api.services.project_prs import ChangeSnapshotRow
from brain_api.services.projection import (
    ProjectionInputs,
    compute_projection,
    derive_gate_recommendation,
)
from brain_core.atoms.readiness import ReadinessReason


def create_candidate(band="ready", score=85, impact=1.0, blocked=False) -> ChangeSnapshotRow:
    return ChangeSnapshotRow(
        change_id="c_cand",
        score=score,
        score_unit=score / 100.0,
        band=band,
        confidence=0.9,
        impact_weight=impact,
        evidence_completeness=1.0,
        change_status="open",
        is_policy_blocked=blocked,
    )


def test_compute_projection_math():
    proj_rows = [
        ChangeSnapshotRow(
            change_id="c1",
            score=90,
            score_unit=0.9,
            band="ready",
            confidence=0.9,
            impact_weight=2.0,
            evidence_completeness=1.0,
            change_status="merged",
            is_policy_blocked=False,
        )
    ]
    candidate = create_candidate(score=50, impact=2.0)
    reasons = [
        ReadinessReason(
            code="R_MED", severity="medium", component="test", description="", mitigation=""
        ),
        ReadinessReason(
            code="R_LOW_1", severity="low", component="test", description="", mitigation=""
        ),
        ReadinessReason(
            code="R_LOW_2", severity="low", component="test", description="", mitigation=""
        ),
        ReadinessReason(
            code="R_INFO", severity="info", component="test", description="", mitigation=""
        ),
    ]

    inp = ProjectionInputs(
        project_rows=proj_rows,
        candidate=candidate,
        candidate_reasons=reasons,
        candidate_band="warn",
        candidate_confidence=0.8,
        has_critical_risk=False,
        has_kev_critical=False,
        has_tier0_autonomous=False,
        missing_critical_evidence=False,
    )

    res = compute_projection(inp)
    assert res.project_score_now == 90.0
    assert res.project_score_if_merged == (90 * 2.0 + 50 * 2.0) / 4.0  # 70.0
    assert res.delta == -20.0
    assert res.change_score == 50
    assert res.impact_weight == 2.0
    # Medium first, then low sorted by code, capped at 5
    assert res.top_reason_codes == ["R_MED", "R_LOW_1", "R_LOW_2", "R_INFO"]
    assert res.gate_recommendation == "NEEDS_REVIEW"


@pytest.mark.parametrize(
    ("band", "critical_reason", "policy_blocked", "tier0_auto", "kev", "conf", "missing_ev", "mediums", "expected"),
    [
        ("blocked", False, False, False, False, 0.9, False, 0, "NOT_READY"),  # rule 1
        ("ready", True, False, False, False, 0.9, False, 0, "NOT_READY"),   # rule 2
        ("ready", False, True, False, False, 0.9, False, 0, "NOT_READY"),   # rule 3
        ("ready", False, False, True, False, 0.9, False, 0, "NOT_READY"),   # rule 4
        ("ready", False, False, False, True, 0.9, False, 0, "NOT_READY"),   # rule 5
        ("warn", False, False, False, False, 0.9, False, 0, "NEEDS_REVIEW"), # rule 6
        ("ready", False, False, False, False, 0.2, False, 0, "NEEDS_REVIEW"), # rule 7 (< 0.3)
        ("ready", False, False, False, False, 0.9, True, 0, "NEEDS_REVIEW"),  # rule 8
        ("ready", False, False, False, False, 0.9, False, 1, "NEEDS_REVIEW"), # rule 9
        ("ready", False, False, False, False, 0.9, False, 0, "READY"),        # rule 10
        ("ready", False, False, False, False, 0.5, False, 0, "NEEDS_REVIEW"), # rule 11 (0.3 <= conf < 0.6)
    ]
)
def test_derive_gate_recommendation(band, critical_reason, policy_blocked, tier0_auto, kev, conf, missing_ev, mediums, expected):
    reasons = []
    if critical_reason:
        reasons.append(ReadinessReason(code="C1", severity="critical", component="", description="", mitigation=""))
    for i in range(mediums):
        reasons.append(ReadinessReason(code=f"M{i}", severity="medium", component="", description="", mitigation=""))
        
    candidate = create_candidate(band=band, blocked=policy_blocked)
    inp = ProjectionInputs(
        project_rows=[],
        candidate=candidate,
        candidate_reasons=reasons,
        candidate_band=band,
        candidate_confidence=conf,
        has_critical_risk=critical_reason,
        has_kev_critical=kev,
        has_tier0_autonomous=tier0_auto,
        missing_critical_evidence=missing_ev,
        confidence_high_threshold=0.6,
        confidence_low_threshold=0.3,
    )
    assert derive_gate_recommendation(inp) == expected
