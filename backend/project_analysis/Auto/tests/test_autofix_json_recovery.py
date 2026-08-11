"""Tests for AutoFix JSON recovery, repair-loop retry, and tier assignment fixes."""

from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from project_analysis.Auto.llm.contracts import LLMResponse, LLMUsage
from project_analysis.Auto.llm.json_parse import (
    decode_patch_diff_from_dict,
    extract_unified_diff_block,
    recover_llm_json_object,
    validate_unified_diff,
)
from project_analysis.Auto.llm.patch_agent import PatchAgent
from project_analysis.Auto.llm.simulation_agent import SimulationAgent
from project_analysis.Auto.finding_normalizer import finding_prompt_block, normalize_finding_for_autofix
from project_analysis.Auto.docker_config import (
    has_weak_compose_secret_default,
    suggest_required_env_syntax,
    validate_compose_secret_fix,
)


_GOOD_DIFF = (
    "--- a/src/auth.py\n+++ b/src/auth.py\n@@ -1,3 +1,3 @@\n"
    " # file\n-old\n+new\n # end\n"
)
_B64_DIFF = base64.b64encode(_GOOD_DIFF.encode()).decode()


def test_decode_base64_diff():
    diff, source = decode_patch_diff_from_dict(
        {"patch_available": True, "diff_encoding": "base64", "unified_diff_b64": _B64_DIFF}
    )
    assert source == "base64"
    assert "-old" in diff
    assert "+new" in diff


def test_decode_diff_lines():
    diff, source = decode_patch_diff_from_dict(
        {
            "patch_available": True,
            "diff_lines": [
                "--- a/src/auth.py",
                "+++ b/src/auth.py",
                "@@ -1,3 +1,3 @@",
                " # file",
                "-old",
                "+new",
                " # end",
            ],
        }
    )
    assert source == "diff_lines"
    assert validate_unified_diff(diff)


def test_decode_legacy_unified_diff():
    diff, source = decode_patch_diff_from_dict({"unified_diff": _GOOD_DIFF})
    assert source == "legacy:unified_diff"
    assert diff == _GOOD_DIFF.strip()


def test_invalid_json_recovery_from_raw_diff_block():
    raw = f"Here is the patch:\n```diff\n{_GOOD_DIFF}\n```"
    result = recover_llm_json_object(raw)
    assert result.json_recovered is True
    assert result.data is not None
    assert validate_unified_diff(result.recovered_diff)


def test_extract_unified_diff_block():
    raw = f"noise\n{_GOOD_DIFF}\ntrailer"
    assert validate_unified_diff(extract_unified_diff_block(raw))


def test_patch_agent_parses_base64_response():
    payload = {
        "schema_version": "autofix.patch_agent.v1",
        "patch_available": True,
        "diff_encoding": "base64",
        "unified_diff_b64": _B64_DIFF,
        "security_fix_summary": "fixed",
    }
    agent = PatchAgent()
    result = agent._parse_response(
        LLMResponse(
            candidates=[],
            raw_response=json.dumps(payload),
            model="claude-sonnet",
            usage=LLMUsage(),
            finish_reason="stop",
        ),
        source_file=Path("src/auth.py"),
    )
    assert result.success is True
    assert "+new" in result.diff
    assert result.parse_metadata.get("diff_source") == "base64"


def test_patch_agent_parses_diff_lines_response():
    payload = {
        "patch_available": True,
        "diff_lines": _GOOD_DIFF.strip().splitlines(),
    }
    agent = PatchAgent()
    result = agent._parse_response(
        LLMResponse(
            candidates=[],
            raw_response=json.dumps(payload),
            model="m",
            usage=LLMUsage(),
            finish_reason="stop",
        ),
        source_file=Path("src/auth.py"),
    )
    assert result.success is True
    assert result.parse_metadata.get("diff_source") == "diff_lines"


def test_repair_loop_v2_retries_invalid_json(monkeypatch):
    from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway, patch_response
    from project_analysis.Auto.llm.repair_loop_v2 import run_repair_loop_v2

    calls = {"n": 0}

    class RetryGateway(FakeLLMGateway):
        def complete_json(self, prompt, *, purpose="", system_prompt="", **kwargs):
            calls["n"] += 1
            if purpose == "patch_agent" and calls["n"] == 1:
                return LLMResponse(
                    candidates=[],
                    raw_response="{ not valid json",
                    model="claude-sonnet",
                    usage=LLMUsage(),
                    finish_reason="stop",
                )
            if purpose == "patch_agent":
                return patch_response(_GOOD_DIFF, model="claude-sonnet")
            return super().complete_json(prompt, purpose=purpose, system_prompt=system_prompt)

    gw = RetryGateway(scripted_responses=[])
    finding = {"id": "f1", "title": "Test", "severity": "medium"}
    result = run_repair_loop_v2(
        finding=finding,
        source_code="old\n",
        source_file=Path("src/auth.py"),
        language="python",
        gateway=gw,
    )
    assert calls["n"] >= 2
    assert result.llm_repair_attempts >= 2 or result.diff.strip() != ""


def test_simulation_invalid_json_routes_tier2_when_patch_valid():
    from project_analysis.Auto.llm.simulation_agent import SimulationAgent

    source = " # file\nold\n # end\n"
    diff = (
        "--- a/src/auth.py\n+++ b/src/auth.py\n@@ -1,3 +1,3 @@\n"
        " # file\n-old\n+new\n # end\n"
    )
    agent = SimulationAgent()
    verdict = agent.verify(
        finding={"id": "f1", "title": "Secret", "severity": "high"},
        original_code=source,
        diff=diff,
        language="python",
        gateway=_BrokenThenBrokenGateway(),
        deterministic_checks={"diff_apply": "passed", "patch_safety": "pass", "syntax": "pass"},
        source_path="src/auth.py",
    )
    assert verdict.recommended_tier == "TIER_2"
    assert verdict.parse_error is True
    assert verdict.is_fail is False


class _BrokenThenBrokenGateway:
    def complete_json(self, prompt, *, purpose="", system_prompt="", **kwargs):
        return LLMResponse(
            candidates=[],
            raw_response="{ broken",
            model="m",
            usage=LLMUsage(),
            finish_reason="stop",
        )

    def health(self):
        return {"provider": "fake", "model": "m"}


def test_assign_tier_with_exploit_validation_no_typeerror():
    from project_analysis.Auto.models import FixPattern, FixType, MatchConditions, ValidationResults
    from project_analysis.Auto.tiering import assign_tier
    from project_analysis.Auto.v2_models import ExploitReplayStatus, ExploitValidation, ExploitType

    from project_analysis.Auto.models import ValidationRules

    pattern = FixPattern(
        id="test",
        match_conditions=MatchConditions(title_keywords=("test",), archetypes=("test",)),
        fix_type=FixType.DETERMINISTIC,
        language="python",
        codemod_function=None,
        validation_rules=ValidationRules(),
        confidence_base=0.8,
    )
    validation = ValidationResults(
        syntax="pass",
        static="pass",
        semantic="pass",
        safe=True,
        exploit_replay="pass",
        diff_consistency="pass",
    )
    ev = ExploitValidation(status=ExploitReplayStatus.BLOCKED, confidence=0.9)
    diff = _GOOD_DIFF
    out = assign_tier(
        pattern=pattern,
        validation=validation,
        confidence=0.9,
        has_patch=True,
        ai_assisted=True,
        exploit_status=ev.status,
        exploit_type=ExploitType.OTHER,
        severity="high",
        diff=diff,
        simulation_passed=True,
        simulation_confidence=0.9,
        exploit_validation=ev,
    )
    assert out.tier is not None


def test_finding_normalization_prevents_unknown():
    raw = {
        "id": "abc-123",
        "categories": ["hardcoded_secret"],
        "file_path": "src/auth.py",
        "locations": [{"file": "src/auth.py"}],
        "title": "Hardcoded secret",
        "severity": "high",
    }
    norm = normalize_finding_for_autofix(raw)
    block = finding_prompt_block(norm)
    assert block["finding_id"] == "abc-123"
    assert block["title"] != ""
    assert block["file_path"] == "src/auth.py"
    assert block["categories"] == ["hardcoded_secret"]


def test_docker_compose_secret_fix_avoids_weak_default():
    original = "environment:\n  POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-changeme}\n"
    fixed = f"environment:\n  POSTGRES_PASSWORD: {suggest_required_env_syntax('POSTGRES_PASSWORD')}\n"
    assert has_weak_compose_secret_default(original)
    assert not has_weak_compose_secret_default(fixed)
    ok, reasons = validate_compose_secret_fix(original, fixed)
    assert ok is True
    assert not reasons


def test_medium_high_severity_can_reach_tier1(monkeypatch):
    monkeypatch.setenv("AUTOFIX_ENABLE_LLM_TIER1", "1")
    monkeypatch.setenv("AUTOFIX_REQUIRE_SIMULATION_FOR_LLM", "0")
    from project_analysis.Auto.policy.contracts import ConfidenceDecision, FixCandidateSummary, ValidationSummary, EvidenceSummary
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    for severity in ("medium", "high"):
        candidate = FixCandidateSummary(
            source="bounded_llm",
            diff_changed_lines=4,
            files_touched=1,
            base_pattern_confidence=0.85,
            severity=severity,
            metadata={"simulation_passed": True, "simulation_confidence": 0.9, "has_patch": True},
        )
        validation = ValidationSummary(
            syntax_passed=True,
            static_passed=True,
            semantic_passed=True,
            patch_safety_passed=True,
            exploit_replay_passed=True,
            exploit_replay_status="not_run",
            diff_consistency_passed=True,
            invariants_passed=True,
            all_required_passed=True,
        )
        decision = assign_tier_v2(
            candidate,
            validation,
            EvidenceSummary(source="stub"),
            ConfidenceDecision(score=0.85, base_score=0.85),
        )
        assert decision.tier != "TIER_3", f"{severity} should not auto-Tier-3: {decision.reasons}"


def test_fake_provider_rejected_outside_tests(monkeypatch, caplog):
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    monkeypatch.delenv("CI_TEST", raising=False)
    monkeypatch.delenv("AUTOFIX_ALLOW_FAKE_IN_PRODUCTION", raising=False)
    import logging

    with caplog.at_level(logging.WARNING, logger="project_analysis.Auto.llm.config"):
        from project_analysis.Auto.llm.config import validate_production_provider

        validate_production_provider("fake")
    assert any("MISCONFIGURATION" in r.message for r in caplog.records)


def test_integration_invalid_json_does_not_collapse_all_tier3(monkeypatch, tmp_path):
    """31-finding style: invalid JSON on first attempt should retry, not immediate Tier 3."""
    from project_analysis.Auto.engine import AutoFixEngine
    from project_analysis.Auto.llm.contracts import LLMResponse, LLMUsage

    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
    monkeypatch.setenv("AUTOFIX_USE_REPAIR_LOOP", "1")

    attempt = {"n": 0}

    class FlakyGateway:
        def complete_json(self, prompt, *, purpose="", system_prompt="", **kwargs):
            attempt["n"] += 1
            if purpose == "patch_agent" and attempt["n"] <= 2:
                return LLMResponse(
                    candidates=[],
                    raw_response="not-json",
                    model="claude-sonnet",
                    usage=LLMUsage(),
                    finish_reason="stop",
                )
            if purpose == "patch_agent":
                body = {
                    "patch_available": True,
                    "diff_encoding": "base64",
                    "unified_diff_b64": _B64_DIFF,
                }
                return LLMResponse(
                    candidates=[],
                    raw_response=json.dumps(body),
                    model="claude-sonnet",
                    usage=LLMUsage(),
                    finish_reason="stop",
                )
            if purpose == "simulation_agent":
                body = {
                    "schema_version": "autofix.simulation_agent.v1",
                    "passed": True,
                    "confidence": 0.9,
                    "recommended_tier": "TIER_1",
                    "security_fixed": True,
                    "behavior_preserved": True,
                }
                return LLMResponse(
                    candidates=[],
                    raw_response=json.dumps(body),
                    model="claude-sonnet",
                    usage=LLMUsage(),
                    finish_reason="stop",
                )
            return LLMResponse(
                candidates=[],
                raw_response="{}",
                model="claude-sonnet",
                usage=LLMUsage(),
                finish_reason="stop",
            )

        def health(self):
            return {"provider": "fake", "model": "claude-sonnet"}

        def generate_fix(self, *a, **k):
            raise NotImplementedError

        def repair_fix(self, *a, **k):
            raise NotImplementedError

        def rank_candidates(self, *a, **k):
            raise NotImplementedError

    engine = AutoFixEngine(project_id=99, llm_gateway=FlakyGateway(), auto_merge=False)
    src = tmp_path / "src" / "auth.py"
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(" # file\nold\n # end\n", encoding="utf-8")
    findings = []
    for i in range(3):
        findings.append(
            {
                "id": f"f{i}",
                "title": f"Finding {i}",
                "category": "hardcoded_secret",
                "severity": "medium",
                "file_path": str(src),
                "locations": [{"file": str(src), "line": 1}],
            }
        )
    with patch.object(engine.classifier, "classify", return_value=None), patch(
        "project_analysis.Auto.engine.resolve_pattern_from_intent", return_value=None
    ):
        report = engine.run({"findings": findings})
    results = report["autofix_results"]
    assert len(results) == 3
    assert report["llm_run_metadata"].get("cost_guard") is not None
    # Invalid JSON on early attempts must not prevent patch recovery entirely.
    assert any(r.get("patch", "").strip() for r in results), (
        "Expected at least one finding to recover a patch after invalid_json retries"
    )
    assert not all(r.get("strategy") == "processing_error" for r in results)
    parse_meta = [
        (r.get("metadata") or {}).get("parse_recovery")
        for r in results
        if (r.get("metadata") or {}).get("parse_recovery")
    ]
    assert parse_meta, "Expected parse_recovery metadata in autofix_results"
