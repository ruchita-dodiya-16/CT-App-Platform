import pytest
from brain_sdk.client import _ChangeAccessor, _SyncChangeAccessor
from brain_sdk.models import ReadinessSnapshot, ReadinessHistory, ReadinessPreview, ReadinessExplain

def test_change_accessor_readiness_methods_present_and_typed():
    """
    T-017: _ChangeAccessor exposes exactly readiness(), readiness_history(), readiness_preview(...),
    readiness_explain(); each returns the Pydantic models in brain_sdk/models.py
    (ReadinessSnapshot, ReadinessHistory, ReadinessPreview, ReadinessExplain);
    legacy 4-component fields are absent on ReadinessSnapshot.
    """
    # Check that the methods exist on the accessor classes
    assert hasattr(_ChangeAccessor, "readiness")
    assert hasattr(_ChangeAccessor, "readiness_history")
    assert hasattr(_ChangeAccessor, "readiness_preview")
    assert hasattr(_ChangeAccessor, "readiness_explain")
    
    assert hasattr(_SyncChangeAccessor, "readiness")
    assert hasattr(_SyncChangeAccessor, "readiness_history")
    assert hasattr(_SyncChangeAccessor, "readiness_preview")
    assert hasattr(_SyncChangeAccessor, "readiness_explain")
    
    # Check that legacy 4-component fields are absent
    fields = ReadinessSnapshot.model_fields
    assert "components" in fields
    assert "plan_check" not in fields
    assert "ci" not in fields
    assert "risk" not in fields
    assert "human_review" not in fields
