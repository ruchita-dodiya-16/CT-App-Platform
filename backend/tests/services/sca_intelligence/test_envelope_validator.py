import pytest

from ai_engine.sca_intelligence.envelope import (
    EnvelopeRejection,
    LLMAugmentation,
    PackageRef,
    Provenance,
    validate_envelope,
)
from services.sca.models import (
    AdvisoryRef,
    PackageFinding,
    ResultMetadata,
    VerifyDependenciesResult,
)


def test_envelope_validator():
    """
    SPEC §16 row 13.3
    (a) Valid envelope passes.
    (b) Unknown package in packages_referenced -> EnvelopeRejection.
    (c) Unknown advisory -> EnvelopeRejection.
    """
    result = VerifyDependenciesResult(
        verdict="block",
        summary="Test",
        blocked_packages=[
            PackageFinding(
                ecosystem="npm",
                name="lodash",
                requested_specifier="4.17.15",
                resolved_version="4.17.15",
                severity="high",
                reason_codes=["known_vulnerability"],
                confidence="high",
                reason="Test",
                advisories=[AdvisoryRef(id="CVE-2019-10744", severity="high", url="http://test")],
            )
        ],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026-05-04T12:00:00Z", data_sources=[]),
    )

    def create_envelope(packages, advisories):
        return LLMAugmentation(
            kind="explanatory",
            confidence="high",
            text="Test",
            provenance=Provenance(
                deterministic_signals_used=[],
                packages_referenced=packages,
                advisories_referenced=advisories,
                reasoning_inputs=[],
            ),
            rationale="Test",
            model_id="test",
            prompt_version="test",
            cache_hit=False,
            generated_at="2026-05-04T12:00:00Z",
            redaction_applied=False,
        )

    # (a) Valid envelope passes
    valid_env = create_envelope(packages=[PackageRef(ecosystem="npm", name="lodash")], advisories=["CVE-2019-10744"])
    validate_envelope(valid_env, result)  # Should not raise

    # (b) Unknown package
    invalid_pkg_env = create_envelope(
        packages=[PackageRef(ecosystem="npm", name="unknown-pkg")], advisories=["CVE-2019-10744"]
    )
    with pytest.raises(EnvelopeRejection, match="package_not_in_provenance:npm:unknown-pkg"):
        validate_envelope(invalid_pkg_env, result)

    # (c) Unknown advisory
    invalid_adv_env = create_envelope(packages=[PackageRef(ecosystem="npm", name="lodash")], advisories=["CVE-UNKNOWN"])
    with pytest.raises(EnvelopeRejection, match="advisory_not_in_provenance:CVE-UNKNOWN"):
        validate_envelope(invalid_adv_env, result)
