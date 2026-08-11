import pytest
from linkers.readiness_scorer import _band

def test_banding_table_covers_score_confidence_critical():
    """
    T-003: _band(score=85,confidence=0.7,has_critical=False)='ready';
    (75,0.7,False)='warn'; (55,0.7,False)='blocked'; (85,0.25,False)='blocked';
    (85,0.5,False)='warn'; (85,0.7,True)='blocked'.
    """
    assert _band(85, 0.7, False) == "ready"
    assert _band(75, 0.7, False) == "warn"
    assert _band(55, 0.7, False) == "blocked"
    assert _band(85, 0.25, False) == "blocked"
    assert _band(85, 0.5, False) == "warn"
    assert _band(85, 0.7, True) == "blocked"
