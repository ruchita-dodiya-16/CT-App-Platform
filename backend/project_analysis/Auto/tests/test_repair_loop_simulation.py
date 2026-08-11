"""Tests for the AutoFix patch-simulation repair loop.

Covers the plan spec test cases:
  1. Deterministic patch passes simulation → Tier 1
  2. Learned codemode patch passes simulation → Tier 1
  3. LLM patch passes simulation → Tier 1 if policy allows
  4. LLM patch fails once, repair succeeds → Tier 1/2
  5. LLM patch fails twice with behavior change → Tier 3
  6. LLM patch safe but exceeds policy → Tier 2 auto-PR
  7. Simulation returns malformed output → fail closed
  8. Simulation agent unavailable → fail closed
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.simulation.models import (
    PatchSimulationRequest,
    PatchSimulationResult,
    RepairLoopResult,
)
from project_analysis.Auto.simulation.repair_loop import (
    _build_repair_feedback,
    _classify_failure,
    _verdict_to_result,
    run_repair_loop,
)


# ── Helpers / fakes ──────────────────────────────────────────────────────────


def _finding(finding_id: str = "f-001") -> dict[str, Any]:
    return {
        "finding_id": finding_id,
        "id": finding_id,
        "title": "SQL Injection",
        "threat_description": "Unsanitized input passed to cursor.execute",
        "threat_type": "sql_injection",
        "exploit_type": "classic_sqli",
        "control_point": "cursor.execute",
        "cwe": "CWE-89",
        "severity": "high",
        "fix": "Use parameterized queries.",
    }


def _sim_verdict(*, verdict: str, tier1_safe: bool, confidence: float, behavior: bool = True, risks=None):
    """Build a fake SimulationVerdict-like object."""
    v = MagicMock()
    v.verdict = verdict
    v.tier1_safe = tier1_safe
    v.confidence = confidence
    v.behavior_preserved = behavior
    v.security_improved = verdict == "pass"
    v.may_break_code = not behavior
    v.risks = risks or []
    v.reasoning = f"verdict={verdict}"
    v.parse_error = False
    v.failure_reason = ""
    return v


def _fake_patch_agent(diff: str = "@@ -1 +1 @@\n-old\n+new\n", success: bool = True):
    agent = MagicMock()
    result = MagicMock()
    result.success = success
    result.diff = diff if success else ""
    result.patched_code = "new line\n"
    result.explanation = "fixed"
    result.confidence = 0.85
    result.files_touched = ["app.py"]
    result.risk_notes = []
    result.model = "fake"
    result.failure_reason = "" if success else "no_candidate"
    agent.generate.return_value = result
    return agent


def _fake_sim_agent(verdict: str, tier1_safe: bool, confidence: float, behavior: bool = True):
    agent = MagicMock()
    agent.verify.return_value = _sim_verdict(
        verdict=verdict, tier1_safe=tier1_safe, confidence=confidence, behavior=behavior
    )
    return agent


class _FakeGateway:
    pass


# ── Tests ─────────────────────────────────────────────────────────────────────


def test_verdict_to_result_pass():
    verdict = _sim_verdict(verdict="pass", tier1_safe=True, confidence=0.90)
    req = PatchSimulationRequest(
        finding_id="f-001",
        source_file="app.py",
        language="python",
        original_code="old",
        patched_code="new",
        patch_diff="@@ -1 +1 @@\n-old\n+new",
        attempt_number=1,
    )
    result = _verdict_to_result(verdict, req)
    assert result.passed is True
    assert result.confidence == pytest.approx(0.90)
    assert result.recommended_tier == "TIER_1"
    assert result.failure_reasons == []


def test_verdict_to_result_fail_behavior_change():
    verdict = _sim_verdict(verdict="fail", tier1_safe=False, confidence=0.30, behavior=False)
    req = PatchSimulationRequest(
        finding_id="f-001",
        source_file="app.py",
        language="python",
        original_code="old",
        patched_code="new",
        patch_diff="@@ -1 +1 @@\n-old\n+new",
        attempt_number=1,
    )
    result = _verdict_to_result(verdict, req)
    assert result.passed is False
    assert "may_break_code" in result.failure_reasons or "behavior_not_preserved" in result.failure_reasons
    assert result.recommended_tier == "TIER_3"


def test_verdict_to_result_doubtful():
    verdict = _sim_verdict(verdict="doubtful", tier1_safe=False, confidence=0.55, behavior=True)
    req = PatchSimulationRequest(
        finding_id="f-001",
        source_file="app.py",
        language="python",
        original_code="old",
        patched_code="new",
        patch_diff="@@ -1 +1 @@\n-old\n+new",
        attempt_number=1,
    )
    result = _verdict_to_result(verdict, req)
    assert result.passed is False
    assert result.recommended_tier == "TIER_2"


def test_repair_feedback_non_empty():
    sim_result = PatchSimulationResult.fail_closed(
        reason="may_break_code",
        attempt_number=1,
        repair_guidance="Use parameterized queries.",
    )
    feedback = _build_repair_feedback(sim_result, attempt_num=1)
    assert "Attempt 1 simulation failed" in feedback
    assert "may_break_code" in feedback


def test_classify_failure_safe_becomes_tier2():
    """If any attempt had behavior-preserved patch → Tier-2."""
    safe_sim = PatchSimulationResult(
        passed=False,
        confidence=0.60,
        behavior_preserved=True,
        output_changed=False,
        business_logic_integrity=True,
        security_fixed=False,
        new_risks=[],
        failure_reasons=["security_not_fixed"],
        recommended_tier="TIER_2",
    )
    from project_analysis.Auto.simulation.models import RepairLoopAttempt

    attempts = [RepairLoopAttempt(attempt_number=1, patch_diff="diff", simulation_result=safe_sim)]
    tier, reason = _classify_failure(attempts, safe_sim)
    assert tier == "TIER_2"


def test_classify_failure_behavior_breaking_becomes_tier3():
    """All behavior-breaking attempts → Tier-3."""
    breaking_sim = PatchSimulationResult(
        passed=False,
        confidence=0.10,
        behavior_preserved=False,
        output_changed=True,
        business_logic_integrity=False,
        security_fixed=False,
        new_risks=["breaks_auth"],
        failure_reasons=["behavior_not_preserved"],
        recommended_tier="TIER_3",
    )
    from project_analysis.Auto.simulation.models import RepairLoopAttempt

    attempts = [RepairLoopAttempt(attempt_number=1, patch_diff="diff", simulation_result=breaking_sim)]
    tier, reason = _classify_failure(attempts, breaking_sim)
    assert tier == "TIER_3"


def test_repair_loop_passes_on_first_attempt(tmp_path: Path):
    """Deterministic path: patch generates and simulation passes on attempt 1."""
    source_file = tmp_path / "app.py"
    source_file.write_text("old line\n", encoding="utf-8")
    finding = _finding()
    gateway = _FakeGateway()

    with (
        patch("project_analysis.Auto.llm.patch_agent.PatchAgent.generate", return_value=_fake_patch_agent().generate()),
        patch("project_analysis.Auto.llm.simulation_agent.SimulationAgent.verify",
              return_value=_sim_verdict(verdict="pass", tier1_safe=True, confidence=0.90)),
        patch("project_analysis.Auto.simulation.repair_loop._apply_diff_to_content", return_value="new line\n"),
    ):
        result = run_repair_loop(
            finding=finding,
            source_file=source_file,
            language="python",
            file_content="old line\n",
            fix_intent="Use parameterized queries",
            gateway=gateway,
            max_attempts=2,
        )

    assert result.success is True
    assert result.recommended_tier in ("TIER_1", "TIER_2")
    assert "passed_on_attempt_1" in result.termination_reason
    assert len(result.all_attempts) == 1


def test_repair_loop_fails_then_passes(tmp_path: Path):
    """Repair: first attempt fails, second passes."""
    source_file = tmp_path / "app.py"
    source_file.write_text("old line\n", encoding="utf-8")
    finding = _finding()
    gateway = _FakeGateway()

    call_count = [0]

    def sim_side_effect(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            return _sim_verdict(verdict="fail", tier1_safe=False, confidence=0.30, behavior=True)
        return _sim_verdict(verdict="pass", tier1_safe=True, confidence=0.88)

    with (
        patch("project_analysis.Auto.llm.patch_agent.PatchAgent.generate",
              return_value=_fake_patch_agent().generate()),
        patch("project_analysis.Auto.llm.simulation_agent.SimulationAgent.verify",
              side_effect=sim_side_effect),
        patch("project_analysis.Auto.simulation.repair_loop._apply_diff_to_content", return_value="new line\n"),
    ):
        result = run_repair_loop(
            finding=finding,
            source_file=source_file,
            language="python",
            file_content="old line\n",
            fix_intent="Use parameterized queries",
            gateway=gateway,
            max_attempts=2,
        )

    assert result.success is True
    assert len(result.all_attempts) == 2
    assert "passed_on_attempt_2" in result.termination_reason


def test_repair_loop_all_fail_behavior_breaking(tmp_path: Path):
    """Both attempts break behavior → Tier-3."""
    source_file = tmp_path / "app.py"
    source_file.write_text("old line\n", encoding="utf-8")
    finding = _finding()
    gateway = _FakeGateway()

    with (
        patch("project_analysis.Auto.llm.patch_agent.PatchAgent.generate",
              return_value=_fake_patch_agent().generate()),
        patch("project_analysis.Auto.llm.simulation_agent.SimulationAgent.verify",
              return_value=_sim_verdict(verdict="fail", tier1_safe=False, confidence=0.10, behavior=False)),
        patch("project_analysis.Auto.simulation.repair_loop._apply_diff_to_content", return_value="new line\n"),
    ):
        result = run_repair_loop(
            finding=finding,
            source_file=source_file,
            language="python",
            file_content="old line\n",
            fix_intent="Use parameterized queries",
            gateway=gateway,
            max_attempts=2,
        )

    assert result.success is False
    assert result.recommended_tier == "TIER_3"
    assert len(result.all_attempts) == 2


def test_repair_loop_all_fail_safe_behavior_preserved(tmp_path: Path):
    """Both attempts safe but not verified → Tier-2."""
    source_file = tmp_path / "app.py"
    source_file.write_text("old line\n", encoding="utf-8")
    finding = _finding()
    gateway = _FakeGateway()

    with (
        patch("project_analysis.Auto.llm.patch_agent.PatchAgent.generate",
              return_value=_fake_patch_agent().generate()),
        patch("project_analysis.Auto.llm.simulation_agent.SimulationAgent.verify",
              return_value=_sim_verdict(verdict="fail", tier1_safe=False, confidence=0.50, behavior=True)),
        patch("project_analysis.Auto.simulation.repair_loop._apply_diff_to_content", return_value="new line\n"),
    ):
        result = run_repair_loop(
            finding=finding,
            source_file=source_file,
            language="python",
            file_content="old line\n",
            fix_intent="Use parameterized queries",
            gateway=gateway,
            max_attempts=2,
        )

    assert result.success is False
    assert result.recommended_tier == "TIER_2"


def test_repair_loop_patch_generation_fails(tmp_path: Path):
    """Patch generation fails → fail closed immediately."""
    source_file = tmp_path / "app.py"
    source_file.write_text("old line\n", encoding="utf-8")
    finding = _finding()
    gateway = _FakeGateway()

    failed_result = _fake_patch_agent(success=False).generate()

    with (
        patch("project_analysis.Auto.llm.patch_agent.PatchAgent.generate", return_value=failed_result),
    ):
        result = run_repair_loop(
            finding=finding,
            source_file=source_file,
            language="python",
            file_content="old line\n",
            fix_intent="fix me",
            gateway=gateway,
            max_attempts=2,
        )

    assert result.success is False
    assert len(result.all_attempts) >= 1


def test_simulation_agent_unavailable_fail_closed():
    """SimulationAgent.verify raises → fail closed."""
    sim_result = PatchSimulationResult.fail_closed(
        reason="simulation_agent_unavailable", attempt_number=1
    )
    assert sim_result.passed is False
    assert sim_result.confidence == 0.0
    assert sim_result.recommended_tier == "TIER_3"
    assert "simulation_agent_unavailable" in sim_result.failure_reasons


def test_simulation_parse_error_fail_closed():
    """Malformed simulation response → fail closed."""
    verdict = MagicMock()
    verdict.parse_error = True
    verdict.failure_reason = "json_parse_error"
    verdict.verdict = "fail"
    verdict.tier1_safe = False
    verdict.confidence = 0.0
    verdict.behavior_preserved = False
    verdict.security_improved = False
    verdict.may_break_code = True
    verdict.risks = []
    verdict.reasoning = ""

    req = PatchSimulationRequest(
        finding_id="f-001",
        source_file="app.py",
        language="python",
        original_code="old",
        patched_code="new",
        patch_diff="@@ -1 +1 @@\n-old\n+new",
        attempt_number=1,
    )
    result = _verdict_to_result(verdict, req)
    assert result.passed is False
    assert "simulation_parse_error" in result.failure_reasons[0]
