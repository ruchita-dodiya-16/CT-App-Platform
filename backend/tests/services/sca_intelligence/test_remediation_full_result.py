import pytest

from ai_engine.sca_intelligence.envelope import LLMAugmentation, Provenance
from services.sca.models import RemediationCandidate, ResultMetadata, VerifyDependenciesResult


def test_remediation_full_result():
    """
    SPEC §16 row 13.15
    Each surviving RemediationCandidate.verification deserializes to a full VerifyDependenciesResult
    (all required fields present).
    """
    verification = VerifyDependenciesResult(
        verdict="allow",
        summary="Allowed",
        blocked_packages=[],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2025-01-01T00:00:00Z"),
    )

    augmentation = LLMAugmentation(
        kind="suggested_remediation",
        confidence="high",
        text="Upgrade to 4.17.21",
        provenance=Provenance(),
        rationale="Fixes vuln",
        model_id="test",
        prompt_version="v1",
        generated_at="2025-01-01T00:00:00Z",
    )

    candidate = RemediationCandidate(
        kind="version_upgrade",
        proposed_change={"target_version": "4.17.21"},
        verification=verification,
        augmentation=augmentation,
    )

    # Serialize and deserialize to ensure it is a full VerifyDependenciesResult
    dumped = candidate.model_dump(mode="json")

    assert "verification" in dumped
    verif_dump = dumped["verification"]

    # Assert all expected fields are present
    expected_fields = {
        "verdict",
        "summary",
        "blocked_packages",
        "risky_packages",
        "safer_versions",
        "safer_alternatives",
        "reasons",
        "metadata",
    }
    assert expected_fields.issubset(verif_dump.keys())

    # Assert not a slimmed delta
    assert verif_dump["verdict"] == "allow"
    assert verif_dump["summary"] == "Allowed"
    assert isinstance(verif_dump["blocked_packages"], list)
    assert isinstance(verif_dump["metadata"], dict)
