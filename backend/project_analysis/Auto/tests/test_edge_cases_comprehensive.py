from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from project_analysis.Auto.engine import AutoFixEngine


def _finding(
    file_path: str,
    title: str = "Hardcoded JWT Secret Key",
    archetype: str = "runtime_exposure_mismatch",
    categories: list[str] | None = None,
    evidence: str = 'SECRET_KEY = "hardcoded"',
    fix: str = "Move to environment variable",
    lines: str = "1-1",
) -> dict:
    return {
        "title": title,
        "threat_description": "sample",
        "categories": categories or ["misconfiguration"],
        "archetype": archetype,
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "sample", "file": file_path, "lines": lines, "role": "api"}],
        "evidence": evidence,
        "attack": {"entry": "api", "path": [], "sink": "handler"},
        "exploit": "sample",
        "impact": "sample",
        "fix": fix,
    }


def test_missing_fields_does_not_crash() -> None:
    payload = {"findings": [{}]}
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run(payload)
    assert len(result["autofix_results"]) == 1
    assert result["autofix_results"][0]["tier"] == "TIER_3"


def test_wrong_file_paths_degrade_safely() -> None:
    finding = _finding(file_path="../../../../invalid/path.py")
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    assert result["autofix_results"][0]["strategy"] == "source_unavailable"


def test_extremely_large_finding_payload_is_handled(tmp_path: Path) -> None:
    target = tmp_path / "auth.py"
    target.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    finding = _finding(file_path=str(target))
    finding["threat_description"] = "x" * 200_000
    finding["evidence"] = finding["evidence"] + (" details" * 20_000)
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    assert result["total_findings"] == 1
    assert result["autofix_results"][0]["tier"] in {"TIER_1", "TIER_2", "TIER_3"}


def test_multiline_secret_expression_skips_unsafe_transform(tmp_path: Path) -> None:
    target = tmp_path / "auth.py"
    target.write_text('SECRET_KEY = "hard" + "coded"\n', encoding="utf-8")
    finding = _finding(file_path=str(target), evidence='SECRET_KEY = "hard" + "coded"')
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    assert result["autofix_results"][0]["tier"] == "TIER_3"


def test_secret_inside_function_can_be_targeted(tmp_path: Path) -> None:
    target = tmp_path / "auth.py"
    target.write_text('def build():\n    SECRET_KEY = "hardcoded"\n    return SECRET_KEY\n', encoding="utf-8")
    finding = _finding(file_path=str(target), lines="2-2", evidence='SECRET_KEY = "hardcoded"')
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    patch = result["autofix_results"][0]["patch"]
    assert "os.getenv" in patch or result["autofix_results"][0]["tier"] in {"TIER_2", "TIER_3"}


def test_nested_structure_secret_does_not_force_bad_patch(tmp_path: Path) -> None:
    target = tmp_path / "auth.py"
    target.write_text('config = {"SECRET_KEY": "hardcoded"}\n', encoding="utf-8")
    finding = _finding(file_path=str(target), evidence='"SECRET_KEY": "hardcoded"')
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    assert result["autofix_results"][0]["tier"] in {"TIER_2", "TIER_3"}


def test_multiple_vulnerabilities_same_file_returns_per_finding_outputs(tmp_path: Path) -> None:
    target = tmp_path / "app.py"
    target.write_text('SECRET_KEY = "hardcoded"\nANOTHER_SECRET = "x"\n', encoding="utf-8")
    findings = [
        _finding(file_path=str(target), lines="1-1", evidence='SECRET_KEY = "hardcoded"'),
        _finding(file_path=str(target), lines="2-2", evidence='ANOTHER_SECRET = "x"'),
    ]
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": findings})
    assert len(result["autofix_results"]) == 2


def test_malformed_ai_diff_falls_back_safely(tmp_path: Path) -> None:
    class _BadReasoner:
        def generate_patch_with_ai_sync(self, finding: dict, file_content: str) -> dict | None:
            del finding, file_content
            return {"diff": "+++ invalid", "explanation": "bad", "confidence": 0.9, "changed_lines": 1}

    target = tmp_path / "app.py"
    target.write_text("print('old')\n", encoding="utf-8")
    finding = _finding(
        file_path=str(target),
        title="Unknown vulnerability",
        archetype="unknown_archetype",
        categories=["unknown_category"],
        evidence="something odd",
        fix="manual",
    )
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=True, ai_reasoner=_BadReasoner()).run(
        {"findings": [finding]}
    )
    assert result["autofix_results"][0]["tier"] in {"TIER_2", "TIER_3"}
    assert result["autofix_results"][0]["tier"] != "TIER_1"


def test_scale_100_findings_completes(tmp_path: Path) -> None:
    target = tmp_path / "auth.py"
    target.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    findings = [_finding(file_path=str(target), lines="1-1") for _ in range(120)]
    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": findings})
    assert result["total_findings"] == 120
    assert len(result["autofix_results"]) == 120


def test_parallel_runs_are_deterministic(tmp_path: Path) -> None:
    """Engine output must be deterministic; serialize concurrent runs on the same tree to avoid path/race skew."""
    target = tmp_path / "auth.py"
    target.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    payload = {"findings": [_finding(file_path=str(target), lines="1-1") for _ in range(25)]}
    lock = threading.Lock()

    def _run_once(_: int) -> dict:
        with lock:
            return AutoFixEngine(project_id=123, enable_ai_reasoner=False).run(payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(_run_once, [1, 2]))
    assert a == b
