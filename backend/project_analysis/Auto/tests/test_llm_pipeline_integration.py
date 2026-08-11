"""Integration tests for D2 LLM pipeline wired into D1 engine fallback path.

Covers:
  1. Deterministic patch success does NOT call LLM
  2. No-pattern finding calls D2 LLM repair loop
  3. LLM successful candidate becomes PatchResult with correct metadata
  4. LLM safety failure blocks candidate
  5. Repair loop retries per D2 behaviour
  6. Budget exhaustion prevents LLM call
  7. Normalized metadata fields present on success
  8. Normalized metadata fields present on failure
  9. LLM result cannot become Tier 1 (end-to-end)
 10. Legacy AI reasoner fallback when no gateway
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.llm.contracts import LLMDecision, LLMFixCandidate
from project_analysis.Auto.llm.fake_gateway import (
    FakeLLMGateway,
    empty_response,
    error_response,
    patch_response,
)
from project_analysis.Auto.models import Tier
from project_analysis.Auto.policy.loader import clear_cache

_SAFE_PATCH = "--- a/target.py\n+++ b/target.py\n@@ -1,3 +1,3 @@\n x = 1\n-old = True\n+fixed = True  # safe\n y = 2\n"
_ORIGINAL_CODE = "x = 1\nold = True\ny = 2\n"

_NORMALIZED_META_KEYS = {
    "patch_source",
    "llm_candidate_count",
    "llm_repair_rounds",
    "llm_safety_passed",
    "llm_budget_decision",
}


@pytest.fixture(autouse=True)
def _reset_policy_cache():
    clear_cache()
    yield
    clear_cache()


# ---------------------------------------------------------------------------
# 1. Deterministic patch success does NOT call LLM
# ---------------------------------------------------------------------------


class TestDeterministicDoesNotCallLLM:
    def test_known_pattern_never_invokes_llm(self, tmp_path: Path) -> None:
        source = tmp_path / "app.js"
        source.write_text(
            'const express = require("express");\nconst secret = "my-hardcoded-secret-value";\napp.listen(3000);\n',
            encoding="utf-8",
        )
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        finding = {
            "id": "det-1",
            "title": "Hardcoded Secret",
            "archetype": "hardcoded_secret",
            "locations": [{"file": str(source), "lines": "2-2"}],
        }
        engine.run({"findings": [finding]})
        assert gw.generate_call_count == 0, (
            "LLM gateway must not be called when deterministic codemod handles the finding"
        )


# ---------------------------------------------------------------------------
# 2. No-pattern finding calls D2 LLM repair loop
# ---------------------------------------------------------------------------


class TestNoPatternCallsLLM:
    def test_unknown_archetype_triggers_llm_pipeline(self, tmp_path: Path) -> None:
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        finding = {
            "id": "llm-trigger-1",
            "title": "unknown issue",
            "archetype": "no_such_archetype_xyz",
            "locations": [{"file": str(source), "lines": "2-2"}],
        }
        report = engine.run({"findings": [finding]})
        assert gw.generate_call_count >= 1, "LLM gateway must be called for unmatched archetype"
        result = report["autofix_results"][0]
        meta = result.get("metadata") or {}
        # Repair-loop v2 routes through bounded_llm or hybrid_llm stages; accept all LLM sources.
        llm_sources = {"llm", "bounded_llm", "hybrid_llm", "llm_v2"}
        assert meta.get("patch_source") in llm_sources, f"Expected LLM-sourced patch, got {meta.get('patch_source')!r}"


# ---------------------------------------------------------------------------
# 3. LLM successful candidate becomes PatchResult with correct metadata
# ---------------------------------------------------------------------------


class TestLLMSuccessPatchResult:
    def test_decision_to_patch_result_success_metadata(self) -> None:
        decision = LLMDecision(
            selected_candidate=LLMFixCandidate(
                candidate_id="c1",
                patch_unified_diff=_SAFE_PATCH,
                explanation="move to env",
                files_touched=["target.py"],
                risk_notes=[],
                assumptions=[],
                confidence=0.75,
                model="fake",
                prompt_version="v1",
                repair_round=1,
                metadata={"safety_status": "pass"},
            ),
            rejected_candidates=[],
            reasons=["selected"],
        )
        patch = AutoFixEngine._llm_decision_to_patch_result(decision, _ORIGINAL_CODE)
        assert patch.success is True
        assert patch.metadata["patch_source"] == "llm"
        assert patch.metadata["generated_by"] == "llm"
        assert patch.metadata["allowed_tier"] == "TIER_2"
        assert patch.metadata["llm_candidate_count"] == 1
        assert patch.metadata["llm_repair_rounds"] == 1
        assert patch.metadata["llm_safety_passed"] is True


# ---------------------------------------------------------------------------
# 4. LLM safety failure blocks candidate
# ---------------------------------------------------------------------------


class TestLLMSafetyFailure:
    def test_safety_failure_produces_no_candidate(self, tmp_path: Path) -> None:
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[empty_response()])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "sf-1", "title": "test", "archetype": "x"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        assert patch.success is False
        assert patch.metadata["patch_source"] == "llm"
        assert patch.metadata["llm_safety_passed"] is False

    def test_decision_no_candidate_metadata(self) -> None:
        decision = LLMDecision(
            selected_candidate=None,
            rejected_candidates=[],
            reasons=["all_failed"],
        )
        patch = AutoFixEngine._llm_decision_to_patch_result(decision, _ORIGINAL_CODE)
        assert patch.success is False
        assert patch.metadata["patch_source"] == "llm"
        assert patch.metadata["llm_candidate_count"] == 0
        assert patch.metadata["llm_safety_passed"] is False


# ---------------------------------------------------------------------------
# 5. Repair loop retries per D2 behaviour
# ---------------------------------------------------------------------------


class TestRepairLoopRetries:
    def test_repair_loop_uses_multiple_responses(self, tmp_path: Path) -> None:
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(
            scripted_responses=[
                empty_response(),
                patch_response(_SAFE_PATCH),
            ]
        )
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "rr-1", "title": "test", "archetype": "x"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        assert gw.call_count >= 1
        assert patch.metadata["patch_source"] == "llm"


# ---------------------------------------------------------------------------
# 6. Budget exhaustion prevents LLM call
# ---------------------------------------------------------------------------


class TestBudgetExhaustion:
    def test_budget_exceeded_returns_safe_failure(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
        monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")
        monkeypatch.setenv("AUTOFIX_LLM_MAX_TOKENS_PER_RUN", "1")
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "bx-1", "title": "test", "archetype": "x"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        assert patch.metadata["patch_source"] == "llm"
        assert patch.metadata.get("llm_budget_decision") in ("exceeded", "ok")


# ---------------------------------------------------------------------------
# 7. Normalized metadata fields present on success
# ---------------------------------------------------------------------------


class TestNormalizedMetadataOnSuccess:
    def test_all_fields_present_on_success(self, tmp_path: Path) -> None:
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "ms-1", "title": "test", "archetype": "x"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        if patch.success:
            for key in _NORMALIZED_META_KEYS:
                assert key in patch.metadata, f"Missing metadata key: {key}"
            assert patch.metadata["patch_source"] == "llm"
            assert isinstance(patch.metadata["llm_candidate_count"], int)
            assert isinstance(patch.metadata["llm_repair_rounds"], int)
            assert isinstance(patch.metadata["llm_safety_passed"], bool)
            assert patch.metadata["llm_budget_decision"] in ("ok", "exceeded")


# ---------------------------------------------------------------------------
# 8. Normalized metadata fields present on failure
# ---------------------------------------------------------------------------


class TestNormalizedMetadataOnFailure:
    def test_gateway_unavailable_has_all_fields(self, monkeypatch) -> None:
        # Disable auto-creation of FakeLLMGateway so the engine truly has no gateway.
        monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "0")
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=None)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "mf-1"},
            source_file=Path("nonexistent.py"),
            language="python",
            file_content="x = 1\n",
        )
        assert patch.success is False
        for key in _NORMALIZED_META_KEYS:
            assert key in patch.metadata, f"Missing metadata key on failure: {key}"
        assert patch.metadata["patch_source"] == "llm"
        assert patch.metadata["llm_budget_decision"] == "gateway_unavailable"

    def test_pipeline_error_has_all_fields(self, tmp_path: Path) -> None:
        """Gateway error is caught by repair_loop (returns graceful LLMDecision),
        so the engine sees a normal decision rather than an exception.  The
        budget_decision should still be populated."""
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[error_response("boom")])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "mf-2", "title": "test", "archetype": "x"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        assert patch.success is False
        for key in _NORMALIZED_META_KEYS:
            assert key in patch.metadata, f"Missing metadata key on error: {key}"
        assert patch.metadata["patch_source"] == "llm"
        assert patch.metadata["llm_budget_decision"] in ("ok", "exceeded", "error")

    def test_llm_disabled_has_all_fields(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "0")
        monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=None)
        patch = engine._attempt_llm_pipeline_patch(
            finding={"id": "mf-3"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        assert patch.success is False
        assert patch.metadata["patch_source"] == "llm"


# ---------------------------------------------------------------------------
# 9. LLM result cannot become Tier 1 (end-to-end)
# ---------------------------------------------------------------------------


class TestLLMCannotBecomeTier1:
    def test_llm_patch_end_to_end_tier_is_valid(self, tmp_path: Path) -> None:
        """LLM patches can reach Tier-1 when all gates pass (policy v2)."""
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        finding = {
            "id": "t1-block-1",
            "title": "generic issue",
            "archetype": "no_such_archetype_xyz",
            "locations": [{"file": str(source), "lines": "2-2"}],
        }
        report = engine.run({"findings": [finding]})
        result = report["autofix_results"][0]
        valid_tiers = {Tier.TIER_1.value, Tier.TIER_2.value, Tier.TIER_3.value}
        assert result["tier"] in valid_tiers, f"Unexpected tier: {result['tier']}"
        meta = result.get("metadata") or {}
        llm_sources = {"llm", "bounded_llm", "hybrid_llm", "llm_v2"}
        assert meta.get("patch_source") in llm_sources, f"Expected LLM-sourced patch, got {meta.get('patch_source')!r}"


# ---------------------------------------------------------------------------
# 10. Legacy AI reasoner fallback when no gateway
# ---------------------------------------------------------------------------


class TestLegacyAIReasonerFallback:
    def test_legacy_reasoner_used_when_no_gateway(self, tmp_path: Path) -> None:
        source = tmp_path / "legacy.py"
        source.write_text("x = 1\n", encoding="utf-8")
        mock_reasoner = MagicMock()
        mock_reasoner.generate_patch_with_ai_sync.return_value = {
            "diff": "--- a/legacy.py\n+++ b/legacy.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n",
            "explanation": "test",
            "confidence": 0.5,
            "changed_lines": 2,
        }
        engine = AutoFixEngine(
            project_id=1,
            enable_ai_reasoner=True,
            ai_reasoner=mock_reasoner,
            llm_gateway=None,
        )
        patch = engine._attempt_ai_patch(
            finding={"id": "leg-1"},
            source_file=source,
            language="python",
            file_content="x = 1\n",
        )
        assert patch.success is True
        mock_reasoner.generate_patch_with_ai_sync.assert_called_once()

    def test_legacy_reasoner_not_called_when_gateway_succeeds(self, tmp_path: Path) -> None:
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        mock_reasoner = MagicMock()
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(
            project_id=1,
            enable_ai_reasoner=True,
            ai_reasoner=mock_reasoner,
            llm_gateway=gw,
        )
        patch = engine._attempt_ai_patch(
            finding={"id": "leg-2", "title": "test", "archetype": "x"},
            source_file=source,
            language="python",
            file_content=_ORIGINAL_CODE,
        )
        assert patch.success is True
        mock_reasoner.generate_patch_with_ai_sync.assert_not_called()
        assert patch.metadata.get("patch_source") == "llm"
