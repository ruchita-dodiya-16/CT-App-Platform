import pytest
from datetime import datetime, UTC
from linkers.readiness_scorer import score_components, NeoRollup, DEFAULT_WEIGHTS

def test_hard_and_soft_contradictions_detected():
    """
    T-005: test_hard_and_soft_contradictions_detected
    """
    # Hard contradiction: recent_high_incident_overlap=True and ci>=0.9
    counts = NeoRollup(
        change_id="ch_5",
        org_id=1,
        repo_ci_enabled=True,
        n_ci_runs=1,
        sum_passed=1,
        sum_total=1,
        ci_last_event_at=datetime.now(UTC),
        recent_high_incident_overlap=True,
        recent_high_incident_atom_ids=["inc_1"],
        new_high_threat_overlap=True,
        new_high_threat_atom_ids=["th_1"],
        precedents=[{"outcome": "clean"}],
        precedent_last_event_at=datetime.now(UTC),
        criticality="tier_3",
        criticality_present=True,
        service_last_event_at=datetime.now(UTC),
    )
    
    result = score_components(
        counts,
        weights=DEFAULT_WEIGHTS,
        weights_version="prs_v2",
        now=datetime.now(UTC)
    )
    
    assert len(result.contradictions) == 2
    assert any(c.hard for c in result.contradictions)
    assert any(not c.hard for c in result.contradictions)
    assert any(r.code == "contradiction_detected" for r in result.reasons)
