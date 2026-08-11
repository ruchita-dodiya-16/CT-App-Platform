import pytest
from datetime import datetime, UTC
from linkers.readiness_scorer import score_components, NeoRollup, DEFAULT_WEIGHTS

def test_W_below_half_caps_confidence_and_band():
    """
    T-004: When presence vector sums effective_weight W<0.5 (e.g. only plan_check present):
    confidence<=0.5 AND band in {'warn','blocked'} AND band != 'ready'.
    With repo_ci_enabled=True and no ci atoms: ci=0.0 in components, reason code='ci_missing_for_change' present, band<=warn.
    With ServiceAtom.criticality missing: degraded=True, reason code='service_criticality_missing'.
    """
    counts = NeoRollup(
        change_id="ch_4",
        org_id=1,
        n_plan_total=1,
        n_plan_pass=1,
        repo_ci_enabled=True,
        n_ci_runs=0,
        criticality_present=False,
        plan_last_event_at=datetime.now(UTC),
    )
    
    result = score_components(
        counts,
        weights=DEFAULT_WEIGHTS,
        weights_version="prs_v2",
        now=datetime.now(UTC)
    )
    
    assert result.confidence <= 0.5
    assert result.band in {"warn", "blocked"}
    assert result.components.ci == 0.0
    assert any(r.code == "ci_missing_for_change" for r in result.reasons)
    assert result.degraded is True
    assert any(r.code == "service_criticality_missing" for r in result.reasons)
