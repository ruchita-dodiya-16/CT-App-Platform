from __future__ import annotations

from pathlib import Path

from project_analysis.Auto.ai_reasoner import _guard_ai_output
from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.registry import get_pattern_for_finding


def _finding(
    file_path: str,
    title: str,
    archetype: str,
    categories: list[str],
    evidence: str,
    fix: str,
    lines: str = "1-1",
) -> dict:
    return {
        "title": title,
        "threat_description": "security issue",
        "categories": categories,
        "archetype": archetype,
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "sample", "file": file_path, "lines": lines, "role": "api"}],
        "evidence": evidence,
        "attack": {"entry": "api", "path": [], "sink": "handler"},
        "exploit": "sample exploit",
        "impact": "sample impact",
        "fix": fix,
    }


def test_adversarial_misleading_mixed_title_should_be_rejected() -> None:
    finding = _finding(
        file_path="backend/auth.py",
        title="Hardcoded JWT Secret Key and Missing Auth Check",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration", "auth_access_control"],
        evidence='SECRET_KEY = "hardcoded"; endpoint lacks auth',
        fix="Use env and add auth middleware",
    )
    # Adversarial expectation: mixed findings should be rejected or split, not auto-mapped.
    assert get_pattern_for_finding(finding) is None


def test_adversarial_decoy_assignment_in_line_window(tmp_path: Path) -> None:
    source = tmp_path / "auth.py"
    source.write_text(
        'def boot():\n    SECRET_KEY = "decoy"\n    return SECRET_KEY\n\nJWT_SIGNING_KEY = "real_hardcoded"\n',
        encoding="utf-8",
    )
    finding = _finding(
        file_path=str(source),
        title="Hardcoded Secret",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence="hardcoded secret key present",
        fix="Move to environment variable",
        lines="4-4",
    )
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    patch = result["autofix_results"][0]["patch"]
    # Adversarial expectation: only JWT_SIGNING_KEY should be changed, never decoy in boot().
    assert "JWT_SIGNING_KEY = os.getenv" in patch
    assert "SECRET_KEY = os.getenv" not in patch


def test_adversarial_ai_guard_keyword_stuffing_should_reject() -> None:
    finding = _finding(
        file_path="repo/service.py",
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    malicious_small_diff = "\n".join(
        [
            "--- a/repo/service.py",
            "+++ b/repo/service.py",
            "@@ -1,3 +1,5 @@",
            " import os",
            "+# hardcoded secret key fix (keyword stuffing)",
            "+dangerous_runtime_toggle = True",
            ' SECRET_KEY = "hardcoded"',
        ]
    )
    guarded = _guard_ai_output(
        {"diff": malicious_small_diff, "explanation": "safe", "confidence": 0.91},
        finding,
    )
    # Adversarial expectation: irrelevant logic changes should be rejected.
    assert guarded is None


def test_adversarial_invalid_line_hint_does_not_crash(tmp_path: Path) -> None:
    source = tmp_path / "auth.py"
    source.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to env",
        lines="invalid-lines",
    )
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    assert len(result["autofix_results"]) == 1
    assert result["autofix_results"][0]["tier"] in {"TIER_1", "TIER_2", "TIER_3"}
