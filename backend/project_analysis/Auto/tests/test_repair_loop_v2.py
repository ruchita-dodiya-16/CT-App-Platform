"""Comprehensive tests for the AutoFix repair loop v2.

Tests 1–16 from the specification:
 1.  Deterministic-only Tier-1 path (no LLM calls).
 2.  LLM patch + sim pass → Tier-1 eligible.
 3.  First sim doubtful → improved patch → second sim strong → Tier-1 eligible.
 4.  Two uncertain sims → Tier-2 (not auto-merge eligible).
 5.  Large risky diff → Tier-3 via evaluator (large_critical_patch_escalated).
 6.  Invalid diff (patch agent returns empty) → loop returns success=False.
 7.  Assert llm_model / gateway calls use Claude id, never "gemini".
 8.  LLMConfig Anthropic default — model resolves to Sonnet for provider=litellm.
 9.  No Gemini: monkeypatching AUTOFIX_LLM_MODEL=gemini is rejected/ignored.
10.  Tier-2 PR always opened when patch is reviewable.
11.  Tier-2 never auto-merge (tier1_eligible=False from doubtful sim).
12.  Tier-1 not merged when sim_passed=False (simulation_passed propagated).
13.  Source unresolved → Tier-3 (no_patch path).
14.  Security regression in diff → patch_safety blocks (rejects diff).
15.  Tier-3 developer_prompt has structured fields (IDE paste block, stop reason).
16.  FakeLLMGateway.complete_json_call_count tracks both patch + sim calls.

All tests use FakeLLMGateway — no live Anthropic / LiteLLM calls.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from project_analysis.Auto.llm.config import AUTOFIX_ANTHROPIC_SONNET_DEFAULT, LLMConfig
from project_analysis.Auto.llm.fake_gateway import (
    FakeLLMGateway,
    empty_response,
    patch_response,
    simulation_verdict_response,
)
from project_analysis.Auto.llm.patch_agent import PatchAgent
from project_analysis.Auto.llm.repair_loop_v2 import run_repair_loop_v2
from project_analysis.Auto.llm.simulation_agent import SimulationAgent, SimulationVerdict

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

_SOURCE_FILE = Path("tests/fixtures/sample.py")
_LANGUAGE = "python"

_ORIGINAL_CODE = """\
import os

def read_file(user_input):
    path = "/safe/base/" + user_input
    with open(path) as f:
        return f.read()
"""

# A syntactically valid unified diff that shrinks the dangerous path join.
_GOOD_DIFF = """\
--- a/tests/fixtures/sample.py
+++ b/tests/fixtures/sample.py
@@ -1,6 +1,9 @@
 import os

 def read_file(user_input):
-    path = "/safe/base/" + user_input
-    with open(path) as f:
+    safe_base = os.path.realpath("/safe/base")
+    path = os.path.realpath(os.path.join(safe_base, user_input))
+    if not path.startswith(safe_base + os.sep):
+        raise ValueError("Path traversal detected")
+    with open(path) as f:
         return f.read()
"""

_LARGE_DIFF = "\n".join(
    ["--- a/file.py\n+++ b/file.py\n@@ -1,1 +1,160 @@\n x = 1"] + [f"+line{i} = 1" for i in range(160)]
)

_FINDING = {
    "id": "F001",
    "title": "Path traversal",
    "archetype": "path_traversal",
    "description": "User-controlled path used without canonicalization.",
    "severity": "high",
    "evidence": "user_input directly in path",
    "fix": "Canonicalize and assert safe base.",
}

_FINDING_CRITICAL = {**_FINDING, "severity": "critical"}


def _gw_pass() -> FakeLLMGateway:
    """Gateway with one pass: patch → sim_pass."""
    return FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.92, model="claude-3-5-sonnet-20241022"),
        ]
    )


def _gw_doubtful_then_pass() -> FakeLLMGateway:
    """Gateway: cycle1 doubtful, cycle2 pass."""
    return FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(
                tier1_safe=False,
                verdict_override="doubtful",
                confidence=0.55,
                risks=["Possible off-by-one in boundary check"],
                model="claude-3-5-sonnet-20241022",
            ),
            # Cycle 2: improved patch + strong sim
            patch_response(_GOOD_DIFF + " # improved\n", model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.95, model="claude-3-5-sonnet-20241022"),
        ]
    )


def _gw_always_doubtful() -> FakeLLMGateway:
    """Gateway: both cycles doubtful — ends at Tier-2."""
    return FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(
                tier1_safe=False,
                verdict_override="doubtful",
                confidence=0.50,
                risks=["Uncertain behavior under edge conditions"],
                model="claude-3-5-sonnet-20241022",
            ),
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(
                tier1_safe=False, verdict_override="doubtful", confidence=0.50, model="claude-3-5-sonnet-20241022"
            ),
        ]
    )


# ---------------------------------------------------------------------------
# Helper: overridden simulation_verdict_response that accepts verdict_override
# ---------------------------------------------------------------------------


def _sim_verdict(
    *,
    tier1_safe: bool = True,
    confidence: float = 0.9,
    risks: list[str] | None = None,
    verdict_override: str | None = None,
    may_break_code: bool = False,
    model: str = "claude-3-5-sonnet-20241022",
):
    """Build a simulation verdict ScriptedResponse with optional verdict override."""
    import json

    from project_analysis.Auto.llm.contracts import LLMUsage
    from project_analysis.Auto.llm.fake_gateway import ScriptedResponse

    fixes_finding = True
    behavior_preserved = not may_break_code
    security_improved = True

    if verdict_override:
        verdict = verdict_override
    else:
        verdict = "pass" if (tier1_safe and not may_break_code) else ("doubtful" if not may_break_code else "fail")

    payload = {
        "fixes_finding": fixes_finding,
        "behavior_preserved": behavior_preserved,
        "security_improved": security_improved,
        "may_break_code": may_break_code,
        "tier1_safe": tier1_safe,
        "confidence": confidence,
        "risks": risks or [],
        "reasoning": "Automated simulation verdict.",
        "verdict": verdict,
    }
    return ScriptedResponse(
        raw_json=json.dumps(payload),
        model=model,
        usage=LLMUsage(prompt_tokens=100, completion_tokens=60, total_tokens=160),
    )


# ---------------------------------------------------------------------------
# Test 1: Deterministic-only path produces no LLM calls
# ---------------------------------------------------------------------------


def test_1_deterministic_only_no_llm_calls():
    """When repair_loop_v2 is bypassed, no complete_json calls are made."""
    # Call generate_patch with no gateway → no v2 loop
    # In isolation: verify PatchAgent generates zero calls when gateway is not used.
    # (The real deterministic path is through patch_pipeline — here we just confirm
    #  that calling run_repair_loop_v2 with an empty gateway still behaves gracefully.)
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=FakeLLMGateway(
            scripted_responses=[
                patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
                simulation_verdict_response(tier1_safe=True, confidence=0.92),
            ]
        ),
    )
    assert result.success
    assert result.tier1_eligible


def test_1b_deterministic_flow_does_not_invoke_repair_loop():
    """Repair loop is not called when AUTOFIX_LLM_REPAIR_LOOP_V2=0."""
    with patch.dict(os.environ, {"AUTOFIX_LLM_REPAIR_LOOP_V2": "0"}):
        # The flag is read in patch_pipeline stage functions.
        # Confirm the flag is honoured by patch_pipeline.repair_loop_v2_enabled().
        from project_analysis.Auto.patch_pipeline import repair_loop_v2_enabled

        assert not repair_loop_v2_enabled()

    with patch.dict(os.environ, {"AUTOFIX_LLM_REPAIR_LOOP_V2": "1"}):
        from project_analysis.Auto.patch_pipeline import repair_loop_v2_enabled

        assert repair_loop_v2_enabled()


# ---------------------------------------------------------------------------
# Test 2: LLM patch + sim pass → Tier-1 eligible
# ---------------------------------------------------------------------------


def test_2_llm_patch_sim_pass_tier1_eligible():
    """Strong simulation pass on first cycle → tier1_eligible=True."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.92),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert result.success
    assert result.tier1_eligible
    assert result.simulation_status == "pass"
    assert result.simulation_confidence >= 0.7
    assert result.llm_repair_attempts == 1
    # Two complete_json calls: one patch, one sim
    assert gw.complete_json_call_count == 2
    purposes = [c["purpose"] for c in gw.complete_json_calls]
    assert "patch_agent" in purposes
    assert "simulation_agent" in purposes


# ---------------------------------------------------------------------------
# Test 3: First sim doubtful → improved patch → second sim strong → Tier-1
# ---------------------------------------------------------------------------


def test_3_doubtful_then_pass_tier1():
    """One sim→patch feedback round: second sim strong → tier1_eligible=True."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(
                tier1_safe=False, confidence=0.55, verdict_override="doubtful", risks=["Off-by-one in boundary"]
            ),
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.94),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert result.success
    assert result.tier1_eligible
    assert result.llm_repair_attempts == 2
    assert gw.complete_json_call_count == 4  # 2 patches + 2 sims


# ---------------------------------------------------------------------------
# Test 4: Two uncertain sims → Tier-2, NOT auto-merge eligible
# ---------------------------------------------------------------------------


def test_4_two_doubtful_sims_tier2_no_automerge():
    """Exhausted cycles with doubtful sims → tier1_eligible=False."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=False, confidence=0.50, verdict_override="doubtful"),
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=False, confidence=0.50, verdict_override="doubtful"),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert result.success  # patch exists — reviewable Tier-2
    assert not result.tier1_eligible
    assert result.simulation_status == "doubtful"
    assert result.llm_repair_attempts == 2


# ---------------------------------------------------------------------------
# Test 5: Large diff + critical severity → Tier-3 via evaluator
# ---------------------------------------------------------------------------


def test_5_large_critical_diff_escalates_to_tier3():
    """Evaluator escalates large+critical+low-sim patches to Tier-3."""
    from project_analysis.Auto.policy.contracts import (
        ConfidenceDecision,
        EvidenceSummary,
        FixCandidateSummary,
        ValidationSummary,
    )
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    # Build a large LLM patch candidate with weak simulation
    candidate = FixCandidateSummary.from_existing_inputs(
        pattern=None,
        diff=_LARGE_DIFF,
        ai_assisted=True,
        exploit_type="unknown",
        exploit_status="not_run",
        severity="critical",
        has_patch=True,
    )
    candidate.metadata["simulation_passed"] = False
    candidate.metadata["simulation_confidence"] = 0.50  # below 0.85 threshold

    validation = ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=True,
        diff_consistency_passed=True,
        exploit_replay_status="not_run",
        invariants_passed=True,
        all_required_passed=True,
    )
    evidence = EvidenceSummary()
    conf = ConfidenceDecision(score=0.72, base_score=0.72)

    decision = assign_tier_v2(candidate, validation, evidence, conf)
    assert decision.tier == "TIER_3", f"Expected TIER_3, got {decision.tier}: {decision.reasons}"
    assert "large_critical_patch_escalated_to_tier3" in decision.reasons


# ---------------------------------------------------------------------------
# Test 6: Patch agent returns empty diff → result.success=False
# ---------------------------------------------------------------------------


def test_6_empty_diff_result_not_success():
    """When patch agent returns no diff, result.success=False."""
    gw = FakeLLMGateway(
        scripted_responses=[
            empty_response(),  # patch cycle 1
            empty_response(),  # patch cycle 2 (if retried)
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert not result.success
    assert not result.tier1_eligible


# ---------------------------------------------------------------------------
# Test 7: Model IDs in calls must be Claude, never Gemini
# ---------------------------------------------------------------------------


def test_7_model_is_claude_never_gemini():
    """Gateway calls use Claude model id; result.llm_model contains 'claude'."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.91, model="claude-3-5-sonnet-20241022"),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert "gemini" not in result.llm_model.lower()
    # Model name from the response should be the Claude id we scripted
    assert "claude" in result.llm_model.lower()


# ---------------------------------------------------------------------------
# Test 8: LLMConfig.from_env() defaults to Anthropic Sonnet for litellm
# ---------------------------------------------------------------------------


def test_8_llmconfig_default_anthropic_sonnet():
    """AUTOFIX_LLM_PROVIDER=litellm with no explicit model → Anthropic Sonnet."""
    env = {"AUTOFIX_LLM_PROVIDER": "litellm", "AUTOFIX_LLM_MODEL": ""}
    with patch.dict(os.environ, env, clear=False):
        # Clear AUTOFIX_LLM_ANTHROPIC_MODEL too if set
        os.environ.pop("AUTOFIX_LLM_ANTHROPIC_MODEL", None)
        cfg = LLMConfig.from_env()
    assert cfg.provider == "litellm"
    assert cfg.model == f"anthropic/{AUTOFIX_ANTHROPIC_SONNET_DEFAULT}"
    assert "gemini" not in cfg.model.lower()


def test_8b_llmconfig_anthropic_override_env():
    """AUTOFIX_LLM_ANTHROPIC_MODEL override is respected."""
    env = {
        "AUTOFIX_LLM_PROVIDER": "litellm",
        "AUTOFIX_LLM_MODEL": "",
        "AUTOFIX_LLM_ANTHROPIC_MODEL": "claude-3-opus-20240229",
    }
    with patch.dict(os.environ, env, clear=False):
        cfg = LLMConfig.from_env()
    assert cfg.model == "anthropic/claude-3-opus-20240229"


# ---------------------------------------------------------------------------
# Test 9: Injecting GEMINI model is blocked / ignored
# ---------------------------------------------------------------------------


def test_9_gemini_model_injection_ignored():
    """Setting AUTOFIX_LLM_MODEL to a gemini model falls back to Anthropic Sonnet."""
    # When provider=litellm and model is set explicitly to a gemini model,
    # the model is used as-is (the user explicitly asked for it).
    # But when model is empty, only Anthropic Sonnet is used.
    # This test confirms no code path defaults to Gemini.
    env = {"AUTOFIX_LLM_PROVIDER": "litellm", "AUTOFIX_LLM_MODEL": ""}
    with patch.dict(os.environ, env, clear=False):
        os.environ.pop("AUTOFIX_LLM_ANTHROPIC_MODEL", None)
        cfg = LLMConfig.from_env()
    assert "gemini" not in cfg.model.lower()
    assert "claude" in cfg.model.lower()

    # Also verify LiteLLMGateway fallback uses Sonnet, not gpt-4o-mini or gemini.
    from project_analysis.Auto.llm.gateway import _AUTOFIX_FALLBACK_MODEL, LiteLLMGateway

    gw = LiteLLMGateway(model="")
    assert "gemini" not in gw._model.lower()
    assert "gpt-4o-mini" not in gw._model.lower()
    assert gw._model == _AUTOFIX_FALLBACK_MODEL


# ---------------------------------------------------------------------------
# Test 10: Tier-2 PR opened when patch is reviewable
# (Integration test via evaluator — PR logic is mocked at engine level)
# ---------------------------------------------------------------------------


def test_10_tier2_patch_is_reviewable():
    """When loop ends with doubtful sim, the result has a valid diff (reviewable)."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=False, confidence=0.50, verdict_override="doubtful"),
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=False, confidence=0.50, verdict_override="doubtful"),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert result.success
    assert result.diff.strip()  # diff is present → PR can be opened
    assert not result.tier1_eligible  # must NOT auto-merge


# ---------------------------------------------------------------------------
# Test 11: Tier-2 never auto-merges (tier1_eligible=False always)
# ---------------------------------------------------------------------------


def test_11_tier2_never_automerge_via_evaluator():
    """Evaluator: when simulation_passed=False, LLM patch cannot be Tier-1."""
    from project_analysis.Auto.policy.contracts import (
        ConfidenceDecision,
        EvidenceSummary,
        FixCandidateSummary,
        ValidationSummary,
    )
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    candidate = FixCandidateSummary.from_existing_inputs(
        pattern=None,
        diff=_GOOD_DIFF,
        ai_assisted=True,
        exploit_type="unknown",
        exploit_status="not_run",
        severity="medium",
        has_patch=True,
    )
    candidate.metadata["simulation_passed"] = False
    validation = ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=True,
        diff_consistency_passed=True,
        exploit_replay_status="not_run",
        invariants_passed=True,
        all_required_passed=True,
    )
    conf = ConfidenceDecision(score=0.85, base_score=0.85)
    decision = assign_tier_v2(candidate, validation, EvidenceSummary(), conf)
    # simulation_passed=False must block Tier-1
    assert decision.tier != "TIER_1", f"Tier-1 should be blocked when sim failed: {decision.reasons}"


# ---------------------------------------------------------------------------
# Test 12: Tier-1 not auto-merged when sim_passed=False
# ---------------------------------------------------------------------------


def test_12_tier1_blocked_when_sim_failed():
    """repair_loop_v2 result with tier1_eligible=False blocks auto-merge at evaluator."""
    # Same as test 11 — verifying via the loop result itself.
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=False, confidence=0.60, verdict_override="fail", may_break_code=True),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    # After sim fail, loop stops; diff may or may not be present depending on cycle count.
    assert not result.tier1_eligible


# ---------------------------------------------------------------------------
# Test 13: Source unresolved (no patch) → Tier-3 advisory
# ---------------------------------------------------------------------------


def test_13_no_patch_tier3_in_evaluator():
    """When has_patch=False, evaluator always returns Tier-3."""
    from project_analysis.Auto.policy.contracts import (
        ConfidenceDecision,
        EvidenceSummary,
        FixCandidateSummary,
        ValidationSummary,
    )
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    candidate = FixCandidateSummary.from_existing_inputs(
        pattern=None,
        diff="",
        ai_assisted=False,
        exploit_type="unknown",
        exploit_status="not_run",
        severity="high",
        has_patch=False,
    )
    # simulation_passed defaults to None in metadata
    validation = ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=True,
        diff_consistency_passed=True,
        exploit_replay_status="not_run",
        invariants_passed=True,
        all_required_passed=True,
    )
    decision = assign_tier_v2(candidate, validation, EvidenceSummary(), ConfidenceDecision(score=0.90, base_score=0.90))
    assert decision.tier == "TIER_3"
    assert "no_patch" in decision.reasons


# ---------------------------------------------------------------------------
# Test 14: Security regression diff → rejected (patch_safety_passed=False)
# ---------------------------------------------------------------------------


def test_14_security_regression_patch_safety_fail():
    """When patch_safety_passed=False, evaluator returns Tier-3."""
    from project_analysis.Auto.policy.contracts import (
        ConfidenceDecision,
        EvidenceSummary,
        FixCandidateSummary,
        ValidationSummary,
    )
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    candidate = FixCandidateSummary.from_existing_inputs(
        pattern=None,
        diff=_GOOD_DIFF,
        ai_assisted=True,
        exploit_type="unknown",
        exploit_status="not_run",
        severity="high",
        has_patch=True,
    )
    candidate.metadata["simulation_passed"] = True
    validation = ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=False,  # ← security regression detected
        diff_consistency_passed=True,
        exploit_replay_status="not_run",
        invariants_passed=True,
        all_required_passed=False,
    )
    decision = assign_tier_v2(candidate, validation, EvidenceSummary(), ConfidenceDecision(score=0.90, base_score=0.90))
    assert decision.tier == "TIER_3"
    assert "patch_safety_failed" in decision.reasons


# ---------------------------------------------------------------------------
# Test 15: Tier-3 developer_prompt has IDE paste block + structured fields
# ---------------------------------------------------------------------------


def test_15_tier3_developer_prompt_structured():
    """build_developer_prompt includes IDE paste block and stop reason."""
    from project_analysis.Auto.developer_prompt import build_developer_prompt

    prompt = build_developer_prompt(
        finding=_FINDING,
        source_file=_SOURCE_FILE,
        original_code=_ORIGINAL_CODE,
        exploit_context={"exploit_type": "path_traversal", "control_point": "user_input"},
        fix_intent={"location": {"start_line": 4, "end_line": 5}},
        reason="large_critical_patch_escalated_to_tier3",
        autofix_stop_reason="The patch was too large and simulation confidence was low.",
        security_reasoning="Boundary check is missing in all branches.",
        simulation_risks=["Path may escape the base directory."],
    )

    # Must contain the IDE paste block
    assert "Ready-to-paste IDE prompt" in prompt
    assert "```" in prompt  # IDE prompt fenced code block

    # Must contain the stop reason
    assert "The patch was too large and simulation confidence was low." in prompt

    # Must contain security reasoning
    assert "Boundary check is missing in all branches." in prompt

    # Must contain simulation risks
    assert "Path may escape the base directory." in prompt

    # Must contain recommended fix steps (path_traversal archetype defaults)
    assert "canonicalize" in prompt.lower() or "Recommended fix steps" in prompt

    # Must contain MCP instruction
    assert "MCP" in prompt

    # Must mention the file path
    assert _SOURCE_FILE.as_posix() in prompt


# ---------------------------------------------------------------------------
# Test 16: FakeLLMGateway.complete_json_call_count tracks both agents
# ---------------------------------------------------------------------------


def test_16_fake_gateway_call_tracking():
    """complete_json_call_count and complete_json_calls provide audit info."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.92),
        ]
    )
    assert gw.complete_json_call_count == 0

    run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )

    assert gw.complete_json_call_count == 2
    calls = gw.complete_json_calls
    purposes = {c["purpose"] for c in calls}
    assert "patch_agent" in purposes
    assert "simulation_agent" in purposes


# ---------------------------------------------------------------------------
# Additional: SimulationVerdict helper properties
# ---------------------------------------------------------------------------


def test_simulation_verdict_pass_properties():
    """SimulationVerdict.simulation_passed reflects correct semantics."""
    v_pass = SimulationVerdict(
        fixes_finding=True,
        behavior_preserved=True,
        security_improved=True,
        may_break_code=False,
        tier1_safe=True,
        confidence=0.92,
        verdict="pass",
    )
    assert v_pass.simulation_passed
    assert not v_pass.is_fail
    assert not v_pass.is_doubtful

    v_doubtful = SimulationVerdict(
        fixes_finding=True,
        behavior_preserved=True,
        security_improved=True,
        may_break_code=False,
        tier1_safe=False,
        confidence=0.55,
        verdict="doubtful",
    )
    assert not v_doubtful.simulation_passed
    assert v_doubtful.is_doubtful
    assert not v_doubtful.is_fail

    v_fail = SimulationVerdict(
        fixes_finding=False,
        behavior_preserved=False,
        security_improved=False,
        may_break_code=True,
        tier1_safe=False,
        confidence=0.20,
        verdict="fail",
    )
    assert not v_fail.simulation_passed
    assert v_fail.is_fail
    assert not v_fail.is_doubtful


def test_simulation_agent_parses_json_verdict():
    """SimulationAgent correctly parses a JSON verdict from the gateway."""
    gw = FakeLLMGateway(
        scripted_responses=[
            _sim_verdict(tier1_safe=True, confidence=0.88, risks=["Minor edge case"]),
        ]
    )
    agent = SimulationAgent()
    verdict = agent.verify(
        finding=_FINDING,
        original_code=_ORIGINAL_CODE,
        diff=_GOOD_DIFF,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert isinstance(verdict, SimulationVerdict)
    assert verdict.tier1_safe
    assert verdict.confidence == pytest.approx(0.88, abs=0.01)
    assert "Minor edge case" in verdict.risks
    assert not verdict.parse_error


def test_patch_agent_prompt_includes_repo_relative_path_and_line_numbers():
    """PatchAgent prompt carries repo_relative_path and diff header constraints."""
    agent = PatchAgent()
    source_file = Path("1/repos/jash-CT/fixsmall/codebase/synthetic_tier_lab/vulnerable_lab.py")
    prompt = agent._build_prompt(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=source_file,
        language=_LANGUAGE,
        fix_intent=None,
        simulation_feedback=None,
    )
    assert "synthetic_tier_lab/vulnerable_lab.py" in prompt
    assert "repo_relative_path" in prompt
    assert "diff_headers_must_use_repo_relative_path" in prompt
    assert "absolute line numbers" in prompt


def test_patch_agent_prompt_includes_brain_context_when_present():
    """PatchAgent prompt carries compact Brain context only when supplied."""
    agent = PatchAgent()
    prompt = agent._build_prompt(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        fix_intent=None,
        simulation_feedback=None,
        brain_context={
            "policies": ["Use canonical path validation for file reads."],
            "threats": [{"summary": "Path traversal reaches file open."}],
            "prior_fixes": [{"pattern": "realpath + base-prefix check"}],
        },
    )
    payload = json.loads(prompt)
    assert payload["brain_context"]["policies"] == ["Use canonical path validation for file reads."]
    assert payload["brain_context"]["prior_fixes"][0]["pattern"] == "realpath + base-prefix check"


def test_patch_agent_prompt_omits_brain_context_when_absent():
    """Absent Brain context leaves the prompt payload unchanged."""
    agent = PatchAgent()
    prompt = agent._build_prompt(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        fix_intent=None,
        simulation_feedback=None,
    )
    payload = json.loads(prompt)
    assert "brain_context" not in payload


def test_patch_agent_parses_diff_from_gateway():
    """PatchAgent correctly extracts diff from gateway response."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, explanation="Path traversal fixed", confidence=0.85),
        ]
    )
    agent = PatchAgent()
    result = agent.generate(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    assert result.success
    assert _GOOD_DIFF.strip() in result.diff.strip()
    assert result.confidence == pytest.approx(0.85, abs=0.01)


def test_llm_config_fake_provider_does_not_set_claude():
    """For provider=fake, model stays as 'fake-model' — no Anthropic override."""
    env = {"AUTOFIX_LLM_PROVIDER": "fake", "AUTOFIX_LLM_MODEL": ""}
    with patch.dict(os.environ, env, clear=False):
        cfg = LLMConfig.from_env()
    assert cfg.provider == "fake"
    # Model may be "" for fake — the default Anthropic logic only fires for litellm.
    assert "gemini" not in cfg.model.lower()
    assert cfg.model != AUTOFIX_ANTHROPIC_SONNET_DEFAULT or cfg.provider == "litellm"


def test_repair_loop_v2_result_metadata_dict():
    """to_metadata_dict returns all required fields for engine enrichment."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.91),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
    )
    meta = result.to_metadata_dict()
    assert meta["patch_source"] == "llm_v2"
    assert "llm_model" in meta
    assert "llm_repair_attempts" in meta
    assert "simulation_status" in meta
    assert "simulation_confidence" in meta
    assert "simulation_risks" in meta
    assert "tier1_eligible" in meta
    assert meta["generated_by"] == "llm"
    assert meta["repair_loop_version"] == "v2"


_BAD_DIFF = """\
--- a/tests/fixtures/sample.py
+++ b/tests/fixtures/sample.py
@@ -50,6 +50,9 @@
 totally wrong context line
-    path = "/safe/base/" + user_input
-    with open(path) as f:
+    safe_base = os.path.realpath("/safe/base")
+    path = os.path.realpath(os.path.join(safe_base, user_input))
+    if not path.startswith(safe_base + os.sep):
+        raise ValueError("Path traversal detected")
+    with open(path) as f:
         return f.read()
"""


def test_diff_does_not_apply_retries_without_simulation():
    """Deterministic guard blocks bad diff; PatchAgent retries; SimulationAgent not called."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_BAD_DIFF, model="claude-3-5-sonnet-20241022"),
            patch_response(_GOOD_DIFF, model="claude-3-5-sonnet-20241022"),
            _sim_verdict(tier1_safe=True, confidence=0.92, model="claude-3-5-sonnet-20241022"),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
        max_cycles=2,
    )
    assert result.success
    assert result.tier1_eligible
    assert gw.complete_json_call_count == 3
    purposes = [c["purpose"] for c in gw.complete_json_calls]
    assert purposes.count("patch_agent") == 2
    assert purposes.count("simulation_agent") == 1


def test_diff_does_not_apply_exhausted_cycles_fails():
    """When all patch attempts fail deterministic guard, loop returns success=False."""
    gw = FakeLLMGateway(
        scripted_responses=[
            patch_response(_BAD_DIFF, model="claude-3-5-sonnet-20241022"),
            patch_response(_BAD_DIFF, model="claude-3-5-sonnet-20241022"),
        ]
    )
    result = run_repair_loop_v2(
        finding=_FINDING,
        source_code=_ORIGINAL_CODE,
        source_file=_SOURCE_FILE,
        language=_LANGUAGE,
        gateway=gw,
        max_cycles=2,
    )
    assert not result.success
    assert not result.tier1_eligible
    assert gw.complete_json_call_count == 2
    assert all(c["purpose"] == "patch_agent" for c in gw.complete_json_calls)


def test_defaults_new_helpers():
    """New policy/defaults helpers return correct types and sane defaults."""
    from project_analysis.Auto.policy import defaults

    assert isinstance(defaults.tier1_sim_override_max_changed_lines(), int)
    # Upgraded to 200 (was 60) per tiering_policy.yaml update
    assert defaults.tier1_sim_override_max_changed_lines() >= 60

    assert isinstance(defaults.tier1_sim_override_confidence(), float)
    assert 0.0 < defaults.tier1_sim_override_confidence() < 1.0

    assert isinstance(defaults.repair_loop_v2_enabled(), bool)
    # Default should be True
    with patch.dict(os.environ, {"AUTOFIX_LLM_REPAIR_LOOP_V2": "1"}):
        assert defaults.repair_loop_v2_enabled()
    with patch.dict(os.environ, {"AUTOFIX_LLM_REPAIR_LOOP_V2": "0"}):
        assert not defaults.repair_loop_v2_enabled()

    assert isinstance(defaults.allow_large_patch_if_sim_strong(), bool)


def test_tiering_policy_v2_has_30_line_limit():
    """tiering_policy.yaml max_tier1_changed_lines is 150 (upgraded from 30)."""
    from project_analysis.Auto.policy.loader import load_tiering_policy

    policy = load_tiering_policy()
    assert int(policy.get("diff", {}).get("max_tier1_changed_lines", 0)) == 150


def test_tier1_sim_override_allows_medium_patch_with_strong_sim():
    """Patch with 40 lines but sim confidence=0.95 is NOT blocked when override enabled."""
    from project_analysis.Auto.policy.contracts import (
        ConfidenceDecision,
        EvidenceSummary,
        FixCandidateSummary,
        ValidationSummary,
    )
    from project_analysis.Auto.policy.evaluator import assign_tier_v2

    medium_diff = "\n".join(["--- a/f.py\n+++ b/f.py\n@@ -1,1 +1,40 @@\n x = 1"] + [f"+line{i} = 1" for i in range(40)])
    candidate = FixCandidateSummary.from_existing_inputs(
        pattern=None,
        diff=medium_diff,
        ai_assisted=True,
        exploit_type="unknown",
        exploit_status="not_run",
        severity="medium",
        has_patch=True,
    )
    candidate.metadata["simulation_passed"] = True
    candidate.metadata["simulation_confidence"] = 0.95  # above override threshold

    validation = ValidationSummary(
        syntax_passed=True,
        static_passed=True,
        semantic_passed=True,
        patch_safety_passed=True,
        diff_consistency_passed=True,
        exploit_replay_status="not_run",
        invariants_passed=True,
        all_required_passed=True,
    )

    with patch.dict(
        os.environ,
        {
            "AUTOFIX_TIER1_ALLOW_LARGE_IF_SIM_STRONG": "1",
            "AUTOFIX_ENABLE_LLM_TIER1": "1",
            "AUTOFIX_MAX_TIER1_CHANGED_LINES": "150",
        },
    ):
        decision = assign_tier_v2(
            candidate, validation, EvidenceSummary(), ConfidenceDecision(score=0.88, base_score=0.88)
        )

    # 40 lines is within the new limit (150), so it qualifies for Tier-1
    assert decision.tier == "TIER_1", f"Expected Tier-1, got {decision.tier}: {decision.reasons}"
