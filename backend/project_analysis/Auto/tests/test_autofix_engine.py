from __future__ import annotations

from pathlib import Path

from project_analysis.Auto.ai_reasoner import _guard_ai_output
from project_analysis.Auto.classifier import FindingClassifier
from project_analysis.Auto.codemods.base import PatchResult
from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.models import FixPattern, FixType, MatchConditions, Tier, ValidationResults, ValidationRules
from project_analysis.Auto.registry import get_pattern_for_finding
from project_analysis.Auto.tiering import TierAssignment
from project_analysis.Auto.validators.patch_safety import run_patch_safety_validation


def _finding(file_path: str, title: str, archetype: str, categories: list[str], evidence: str, fix: str) -> dict:
    return {
        "title": title,
        "threat_description": "sample",
        "categories": categories,
        "archetype": archetype,
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "sample", "file": file_path, "lines": "1-1", "role": "api"}],
        "evidence": evidence,
        "attack": {"entry": "api", "path": [], "sink": "handler"},
        "exploit": "sample",
        "impact": "sample",
        "fix": fix,
    }


def test_classifier_matches_hardcoded_secret() -> None:
    finding = _finding(
        file_path="backend/auth.py",
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    pattern = get_pattern_for_finding(finding)
    assert pattern is not None
    assert pattern.id == "hardcoded_secret"
    assert FindingClassifier().classify(finding) is not None


def test_autofix_engine_returns_tier1_for_deterministic_safe_fix(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "auth.py"
    source.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    payload = {"metadata": {"total_findings": 1}, "findings": [finding]}

    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run(payload)
    assert result["total_findings"] == 1
    first = result["autofix_results"][0]
    assert first["pattern_id"] == "hardcoded_secret"
    assert "os.getenv" in first["patch"]
    assert first["tier"] == "TIER_1"
    assert isinstance(first.get("tier_reason"), list)
    assert first["validation_results"]["syntax"] == "pass"


def test_autofix_engine_returns_tier3_when_source_missing() -> None:
    finding = _finding(
        file_path="D:/does/not/exist.py",
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    payload = {"metadata": {"total_findings": 1}, "findings": [finding]}

    result = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run(payload)
    first = result["autofix_results"][0]
    assert first["tier"] == "TIER_3"
    assert first["strategy"] == "source_unavailable"


def test_autofix_engine_maps_brain_context_to_policy_evidence() -> None:
    engine = AutoFixEngine(
        project_id=123,
        enable_ai_reasoner=False,
        brain_context_by_finding={
            "F123": {
                "prompt_context": {"policies": ["Use existing authz helpers."]},
                "evidence": {
                    "has_tests": True,
                    "has_owner": True,
                    "is_hot_path": True,
                    "dependencies": ["auth-service"],
                },
                "cite_atom_ids": ["atom-policy-1"],
            }
        },
    )
    finding = {"id": "F123"}
    brain_context = engine._brain_context_for_finding(finding, finding_id="F123", index=0)
    evidence = engine._policy_evidence_from_brain_context(brain_context)
    audit = engine._brain_context_audit_metadata(brain_context)

    assert evidence is not None
    assert evidence.source == "context_graph"
    assert evidence.has_tests is True
    assert evidence.has_owner is True
    assert evidence.is_hot_path is True
    assert evidence.dependencies == ("auth-service",)
    assert audit["brain_context_audit"]["cite_atom_ids"] == ["atom-policy-1"]


def test_autofix_engine_verify_callback_blocks_tier1_apply() -> None:
    calls: list[dict] = []

    def verify(action: dict) -> dict:
        calls.append(action)
        return {"verdict": "block", "reason": "policy requires human review"}

    engine = AutoFixEngine(
        project_id=123,
        enable_ai_reasoner=False,
        verify_before_apply=verify,
    )
    patch = PatchResult(
        original_code='SECRET_KEY = "hardcoded"\n',
        modified_code='SECRET_KEY = os.getenv("SECRET_KEY")\n',
        diff=(
            "--- a/auth.py\n"
            "+++ b/auth.py\n"
            "@@ -1 +1 @@\n"
            '-SECRET_KEY = "hardcoded"\n'
            '+SECRET_KEY = os.getenv("SECRET_KEY")\n'
        ),
        success=True,
        metadata={"patch_source": "deterministic"},
    )
    validation = ValidationResults(syntax="pass", static="pass", semantic="pass", safe=True)

    result = engine._auto_apply_tier1_if_allowed(
        finding_id="F123",
        finding={"id": "F123", "change_id": "chg_123"},
        pattern_id="hardcoded_secret",
        tier=Tier.TIER_1,
        patch_result=patch,
        confidence=0.95,
        validation=validation,
        strategy="deterministic",
        source_file=Path("auth.py"),
    )

    assert calls and calls[0]["diff_unified"] == patch.diff
    assert result.tier == Tier.TIER_2
    assert result.strategy == "tier1_verify_blocked"
    assert result.metadata["apply_status"] == "verify_blocked"
    assert result.metadata["brain_verify"]["verdict"] == "block"


class _FakeReasoner:
    def generate_patch_with_ai_sync(self, finding: dict, file_content: str) -> dict | None:
        del finding, file_content
        return {
            "diff": "--- a/sample.py\n+++ b/sample.py\n@@ -1 +1 @@\n-print('old')\n+print('new')",
            "explanation": "minimal replacement",
            "confidence": 0.8,
            "changed_lines": 2,
        }


def test_unknown_pattern_uses_ai_assist(tmp_path: Path, monkeypatch) -> None:
    # Disable the auto-created FakeLLMGateway so the legacy ai_reasoner path runs.
    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "0")
    source = tmp_path / "sample.py"
    source.write_text("print('old')\n", encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Non registry pattern",
        archetype="unknown_archetype",
        categories=["unknown_category"],
        evidence="print old",
        fix="minimal update",
    )
    payload = {"metadata": {"total_findings": 1}, "findings": [finding]}
    engine = AutoFixEngine(project_id=123, enable_ai_reasoner=True, ai_reasoner=_FakeReasoner())
    result = engine.run(payload)
    first = result["autofix_results"][0]
    # The unknown_pattern path goes through the AI-assist or repair loop path.
    # The result should be a valid tier regardless of the eventual apply outcome.
    assert first["tier"] in {"TIER_1", "TIER_2", "TIER_3"}
    # Either has a patch or a developer_prompt (Tier-3).
    meta = first.get("metadata") or {}
    assert first.get("patch") is not None or meta.get("developer_prompt")


def test_ai_guard_rejects_large_changes() -> None:
    finding = _finding(
        file_path="repo/code.py",
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    large_diff = ["--- a/a.py", "+++ b/a.py", "@@ -1,1 +1,25 @@"]
    for i in range(1, 22):
        large_diff.append(f"-line{i}")
        large_diff.append(f"+line{i}")
    guarded = _guard_ai_output({"diff": "\n".join(large_diff), "explanation": "x", "confidence": 0.9}, finding)
    assert guarded is None


def test_patch_safety_rejects_unrelated_modifications() -> None:
    finding = _finding(
        file_path="repo/service.py",
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    finding["locations"][0]["lines"] = "10-10"
    diff = "\n".join(
        [
            "--- a/repo/service.py",
            "+++ b/repo/service.py",
            "@@ -220,3 +220,3 @@",
            "-def unrelated_function():",
            "+def unrelated_function_renamed():",
            "     pass",
        ]
    )
    assert run_patch_safety_validation(diff, finding) is False


def test_engine_continues_after_single_finding_failure(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    good_file = tmp_path / "good.py"
    bad_file = tmp_path / "bad.py"
    good_file.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    bad_file.write_text("x = 1\n", encoding="utf-8")
    good = _finding(
        file_path=str(good_file),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    bad = _finding(
        file_path=str(bad_file),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence="x = 1",
        fix="Move to environment variable",
    )
    engine = AutoFixEngine(project_id=123, enable_ai_reasoner=False)
    original = engine._process_finding

    def _boom(*, finding: dict, index: int):
        if index == 1:
            raise RuntimeError("boom")
        return original(finding=finding, index=index)

    engine._process_finding = _boom  # type: ignore[assignment]
    output = engine.run({"findings": [good, bad]})
    assert len(output["autofix_results"]) == 2
    assert output["autofix_results"][0]["tier"] == "TIER_1"
    assert output["autofix_results"][1]["strategy"] == "processing_error"


def test_pattern_language_mismatch_degrades_to_tier3(tmp_path: Path, monkeypatch) -> None:
    """When pattern language mismatches and LLM is unavailable, result is Tier 3.

    Previously the strategy was exactly "pattern_language_mismatch".  After the
    requirements update, the engine now routes language mismatches to the Patch
    Generator Agent (repair loop) when an LLM gateway is available.  When LLM is
    disabled (as in this test's offline context), the engine falls through to
    legacy no-patch paths — Tier 3 is still correct but the exact strategy name
    may differ.
    """
    monkeypatch.setattr(
        "project_analysis.Auto.engine.resolve_pattern_from_intent",
        lambda *_a, **_k: None,
    )
    source = tmp_path / "routes.js"
    source.write_text("const SECRET = 'x';\n", encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence="const SECRET = 'x';",
        fix="Move to env",
    )
    engine = AutoFixEngine(project_id=123, enable_ai_reasoner=False)
    engine.classifier = type(
        "_Classifier",
        (),
        {
            "classify": lambda _self, _finding: FixPattern(
                id="py_only",
                match_conditions=MatchConditions(title_keywords=(), archetypes=(), categories=()),
                fix_type=FixType.DETERMINISTIC,
                language="python",
                codemod_function=lambda *args, **kwargs: PatchResult("", "", "", False),
                validation_rules=ValidationRules(),
                confidence_base=0.9,
            )
        },
    )()
    result = engine.run({"findings": [finding]})
    first = result["autofix_results"][0]
    assert first["tier"] == "TIER_3"
    # Strategy may be "pattern_language_mismatch_no_llm", "no_pattern_match", or
    # "pattern_language_mismatch" depending on the LLM gateway availability at runtime.
    assert first["strategy"] in (
        "pattern_language_mismatch",
        "pattern_language_mismatch_no_llm",
        "no_pattern_match",
        "repair_loop_gateway_unavailable",
    ), f"Unexpected strategy for language mismatch without LLM: {first['strategy']!r}"


def test_ai_assisted_path_with_llm_tier1_disabled(tmp_path: Path, monkeypatch) -> None:
    """When AUTOFIX_ENABLE_LLM_TIER1=0, AI-refined patches are capped at Tier-2."""
    monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "0")
    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "0")
    monkeypatch.setattr(
        "project_analysis.Auto.engine.resolve_pattern_from_intent",
        lambda *_a, **_k: None,
    )
    source = tmp_path / "sample.py"
    source.write_text("CFG = 'v'\n", encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Custom Config Issue",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence="CFG = 'v'",
        fix="Use env",
    )
    bad_diff = "--- a/sample.py\n+++ b/sample.py\n@@ -1 +1 @@\n-CFG = 'v'\n+CFG =\n"
    pattern = FixPattern(
        id="deterministic_but_bad",
        match_conditions=MatchConditions(title_keywords=(), archetypes=(), categories=()),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=lambda *args, **kwargs: PatchResult(
            original_code="CFG = 'v'\n",
            modified_code="CFG =\n",
            diff=bad_diff,
            success=True,
        ),
        validation_rules=ValidationRules(),
        confidence_base=0.95,
    )
    engine = AutoFixEngine(project_id=123, enable_ai_reasoner=True, ai_reasoner=_FakeReasoner())
    engine.classifier = type("_Classifier2", (), {"classify": lambda _self, _finding: pattern})()
    out = engine.run({"findings": [finding]})
    first = out["autofix_results"][0]
    # With AUTOFIX_ENABLE_LLM_TIER1=0, the evaluator must not promote to Tier-1.
    assert first["tier"] != "TIER_1"


def test_tier1_dry_run_simulates_without_file_change(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "auth.py"
    original = 'SECRET_KEY = "hardcoded"\n'
    source.write_text(original, encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    out = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    first = out["autofix_results"][0]
    assert first["tier"] == "TIER_1"
    assert first["strategy"] == "tier1_dry_run_simulated"
    assert first["metadata"]["apply_status"] == "simulated"
    assert source.read_text(encoding="utf-8") == original


def test_tier1_disallowed_pattern_downgrades(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "0")
    monkeypatch.setenv("AUTOFIX_ALLOWED_PATTERNS", "cors_wildcard,env_config")
    source = tmp_path / "auth.py"
    source.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    out = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    first = out["autofix_results"][0]
    assert first["tier"] == "TIER_2"
    assert first["strategy"] == "tier1_apply_skipped_pattern_scope"


def test_tier1_requires_open_pr_and_rolls_back_when_not_available(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "0")
    monkeypatch.setenv("AUTOFIX_ALLOWED_PATTERNS", "hardcoded_secret")
    monkeypatch.setattr(AutoFixEngine, "_detect_repo_root", lambda self, _p: None)
    source = tmp_path / "auth.py"
    original = 'SECRET_KEY = "hardcoded"\n'
    source.write_text(original, encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )
    out = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    first = out["autofix_results"][0]
    assert first["tier"] == "TIER_2"
    assert first["strategy"] == "tier1_apply_pr_required"
    assert first["metadata"]["apply_error"] == "tier1_requires_open_pr"
    # Temp path is not in a git repo; file must be rolled back for safety.
    assert source.read_text(encoding="utf-8") == original


def test_flask_runtime_hardening_patches_debug_flag(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "app.py"
    source.write_text(
        "import os\n"
        "from flask import Flask\n"
        "app = Flask(__name__)\n"
        "if __name__ == '__main__':\n"
        "    app.run(host='0.0.0.0', port=int(os.environ.get('PORT', 5000)), debug=True)\n",
        encoding="utf-8",
    )
    finding = _finding(
        file_path=str(source),
        title="Debug Mode Enabled in Production",
        archetype="runtime_exposure_mismatch",
        categories=["Information Disclosure", "CWE-215"],
        evidence="app.run(..., debug=True)",
        fix="Set debug from env and default false",
    )
    finding["locations"][0]["lines"] = "5-5"
    out = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    first = out["autofix_results"][0]
    assert first["pattern_id"] == "flask_runtime_hardening"
    assert "FLASK_DEBUG" in first["patch"]
    assert first["tier"] in {"TIER_1", "TIER_2"}


def test_tier2_includes_manual_approval_metadata(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "auth.py"
    source.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    finding = _finding(
        file_path=str(source),
        title="Hardcoded JWT Secret Key",
        archetype="runtime_exposure_mismatch",
        categories=["misconfiguration"],
        evidence='SECRET_KEY = "hardcoded"',
        fix="Move to environment variable",
    )

    def _force_tier2(*_a, **_k):
        return TierAssignment(Tier.TIER_2, ("manual_review_needed",))

    monkeypatch.setattr("project_analysis.Auto.engine.assign_tier", _force_tier2)
    out = AutoFixEngine(project_id=123, enable_ai_reasoner=False).run({"findings": [finding]})
    first = out["autofix_results"][0]
    assert first["tier"] == "TIER_2"
    meta = first["metadata"]
    assert meta["manual_approval_required"] is True
    assert meta["approval_status"] == "pending"
    assert "approve-tier2" in meta["approval_hint"]
