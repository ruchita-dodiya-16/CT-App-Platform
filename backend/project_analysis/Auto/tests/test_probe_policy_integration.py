"""Probe results flow from validation engine into policy ValidationSummary."""

from __future__ import annotations

import pytest

from project_analysis.Auto.confidence import score_confidence_detailed
from project_analysis.Auto.models import FixPattern, FixType, MatchConditions, ValidationResults, ValidationRules
from project_analysis.Auto.policy.contracts import ValidationSummary
from project_analysis.Auto.policy.loader import clear_cache
from project_analysis.Auto.validators.validation_engine import run_strict_validation


@pytest.fixture(autouse=True)
def _reset_cache() -> None:
    clear_cache()
    yield
    clear_cache()


def _pattern() -> FixPattern:
    return FixPattern(
        id="hardcoded_secret",
        match_conditions=MatchConditions(title_keywords=("secret",), archetypes=("runtime_exposure_mismatch",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.9,
    )


def test_probe_results_in_validation_summary_and_confidence(monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_EXPLOIT_REPLAY_ENABLED", "1")
    monkeypatch.setenv("AUTOFIX_VALIDATOR_PROBES", "noop")

    original = 'import os\nAPI_KEY = "sk-live-xxxx"\n'
    modified = 'import os\nAPI_KEY = os.getenv("API_KEY", "")\n'
    diff = (
        "--- a/auth.py\n+++ b/auth.py\n@@ -1,2 +1,2 @@\n"
        ' import os\n-API_KEY = "sk-live-xxxx"\n'
        '+API_KEY = os.getenv("API_KEY", "")\n'
    )
    finding = {
        "title": "hardcoded secret",
        "archetype": "runtime_exposure_mismatch",
        "locations": [{"file": "auth.py", "lines": "2-2"}],
        "evidence": 'API_KEY = "sk-live-xxxx"',
    }

    vr, _ev = run_strict_validation(
        language="python",
        original_code=original,
        modified_code=modified,
        diff=diff,
        finding=finding,
    )
    assert isinstance(vr, ValidationResults)
    vs = ValidationSummary.from_validation_results(vr)
    assert vs.syntax_passed is True

    cd = score_confidence_detailed(
        pattern=_pattern(),
        validation=vr,
        diff=diff,
        ai_assisted=False,
        validation_summary=vs,
    )
    assert 0.0 <= cd.score <= 1.0
