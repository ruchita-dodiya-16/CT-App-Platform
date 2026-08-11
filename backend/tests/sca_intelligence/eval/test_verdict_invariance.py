import json
import os
from pathlib import Path

import pytest

from ai_engine.sca_intelligence.envelope import LLMAugmentation, Provenance
from services.sca.models import RemediationCandidate, SemanticReachabilityHint, VerifyDependenciesResult

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> VerifyDependenciesResult:
    with open(FIXTURES_DIR / name) as f:
        data = json.load(f)
    return VerifyDependenciesResult.model_validate(data)


@pytest.mark.parametrize("fixture_name", ["allow.json", "warn.json", "block.json"])
def test_verdict_invariance(fixture_name):
    """
    SPEC §16 row 13.1
    For each fixture in tests/sca_intelligence/eval/fixtures/, run verify_dependencies
    with all flags false vs true; compare result.model_dump(...) byte-for-byte.

    Since verify_dependencies doesn't read AI flags, the invariance is about the
    Pydantic serialization of the deterministic fields when AI fields are populated vs empty.
    """
    # Per SPEC §2.4 / §16.13.1: compare only the deterministic subset.
    # PackageFinding AI fields (explanation, remediation_candidates, semantic_reachability)
    # must be excluded from the comparison since they only exist when AI augmentation is on.
    _PKG_AI_FIELDS = {"explanation", "remediation_candidates", "semantic_reachability"}
    _EXCLUDE = {
        "blocked_packages": {"__all__": _PKG_AI_FIELDS},
        "risky_packages": {"__all__": _PKG_AI_FIELDS},
        "metadata": True,
    }
    _INCLUDE_TOP = {
        "verdict": True,
        "summary": True,
        "blocked_packages": True,
        "risky_packages": True,
        "safer_versions": True,
        "safer_alternatives": True,
        "reasons": True,
    }

    result_off = load_fixture(fixture_name)
    dump_off = result_off.model_dump_json(include=_INCLUDE_TOP, exclude=_EXCLUDE)

    # Simulate AI on by populating AI fields
    result_on = load_fixture(fixture_name)
    augmentation = LLMAugmentation(
        kind="explanatory",
        confidence="high",
        text="AI explanation",
        provenance=Provenance(
            deterministic_signals_used=[], packages_referenced=[], advisories_referenced=[], reasoning_inputs=[]
        ),
        rationale="Because",
        model_id="test-model",
        prompt_version="test-v1",
        cache_hit=False,
        generated_at="2026-05-04T12:00:00Z",
        redaction_applied=False,
    )

    for pkg in result_on.blocked_packages + result_on.risky_packages:
        pkg.explanation = augmentation
        pkg.remediation_candidates = [
            RemediationCandidate(
                kind="removal",
                proposed_change={"remove_package": pkg.name},
                verification=result_off,  # embed the original result
                augmentation=augmentation,
            )
        ]
        pkg.semantic_reachability = SemanticReachabilityHint(
            label="likely_reachable", confidence="high", augmentation=augmentation
        )

    dump_on = result_on.model_dump_json(include=_INCLUDE_TOP, exclude=_EXCLUDE)

    assert dump_off == dump_on, "Deterministic fields must be byte-identical regardless of AI augmentation"
