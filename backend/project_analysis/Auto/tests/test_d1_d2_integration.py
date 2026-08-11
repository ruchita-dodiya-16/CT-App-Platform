"""D1 + D2 integration tests — engine wired to LLM gateway, policy v2, evidence."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.llm.contracts import LLMDecision, LLMFixCandidate
from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway, patch_response
from project_analysis.Auto.models import Tier
from project_analysis.Auto.orchestration.evidence import to_policy_evidence
from project_analysis.Auto.orchestration.models import EvidenceSummary as OrchEvidence
from project_analysis.Auto.policy.loader import clear_cache

_SAFE_PATCH = "--- a/target.py\n+++ b/target.py\n@@ -1,3 +1,3 @@\n x = 1\n-old = True\n+fixed = True  # safe\n y = 2\n"
_ORIGINAL_CODE = "x = 1\nold = True\ny = 2\n"


@pytest.fixture(autouse=True)
def _reset_policy_cache() -> None:
    clear_cache()
    yield
    clear_cache()


class TestLlmPipelineAdapter:
    def test_llm_decision_to_patch_result_success(self) -> None:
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
            ),
            rejected_candidates=[],
            reasons=["selected"],
        )
        patch = AutoFixEngine._llm_decision_to_patch_result(decision, _ORIGINAL_CODE)
        assert patch.success is True
        assert patch.metadata.get("generated_by") == "llm"
        assert patch.metadata.get("allowed_tier") == "TIER_2"
        assert "llm_decision" in patch.metadata

    def test_attempt_llm_pipeline_patch_with_fake_gateway(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
        monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        finding = {
            "id": "f-llm-1",
            "title": "generic issue",
            "archetype": "unknown_archetype_xyz",
            "locations": [{"file": str(source), "lines": "2-2"}],
        }
        patch = engine._attempt_llm_pipeline_patch(
            finding=finding,
            source_file=source,
            language="javascript",
            file_content=source.read_text(encoding="utf-8"),
            fix_intent=None,
        )
        assert patch.success is True
        assert patch.metadata.get("generated_by") == "llm"
        assert "llm_budget" in patch.metadata


class TestEvidenceAdapter:
    def test_stub_orchestration_evidence_maps_to_policy_stub(self) -> None:
        orch = OrchEvidence(unavailable_reason="context_graph_not_configured")
        policy = to_policy_evidence(orch)
        assert policy.is_stub is True

    def test_real_orchestration_evidence_maps_to_context_graph(self) -> None:
        orch = OrchEvidence(
            tests_covering=["test_auth.py"],
            owners=["team-a"],
            is_hot_path=True,
        )
        policy = to_policy_evidence(orch)
        assert policy.source == "context_graph"
        assert policy.has_tests is True


class TestAiPathPolicyV2:
    def test_unknown_pattern_ai_uses_policy_metadata(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
        monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(
            project_id=1,
            enable_ai_reasoner=False,
            llm_gateway=gw,
        )
        finding = {
            "id": "unknown-1",
            "title": "mystery issue",
            "archetype": "unknown_archetype_xyz",
            "locations": [{"file": str(source), "lines": "2-2"}],
        }
        report = engine.run({"findings": [finding]})
        result = report["autofix_results"][0]
        meta = result.get("metadata") or {}
        assert "confidence_decision" in meta
        assert "tier_decision" in meta
        assert result["tier"] != Tier.TIER_1.value

    def test_llm_never_reaches_tier1_even_with_high_confidence(self, tmp_path: Path) -> None:
        source = tmp_path / "target.py"
        source.write_text(_ORIGINAL_CODE, encoding="utf-8")
        gw = FakeLLMGateway(scripted_responses=[patch_response(_SAFE_PATCH)])
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, llm_gateway=gw)
        finding = {
            "id": "llm-tier-1",
            "title": "generic issue",
            "archetype": "unknown_archetype_xyz",
            "locations": [{"file": str(source), "lines": "2-2"}],
        }
        report = engine.run({"findings": [finding]})
        result = report["autofix_results"][0]
        assert result["tier"] in (Tier.TIER_2.value, Tier.TIER_3.value)


class TestLegacyFallback:
    def test_legacy_ai_reasoner_when_no_gateway(self, tmp_path: Path) -> None:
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
            finding={"id": "l1"},
            source_file=source,
            language="python",
            file_content="x = 1\n",
        )
        assert patch.success is True
        mock_reasoner.generate_patch_with_ai_sync.assert_called_once()


class TestProbePolicyFlow:
    def test_validation_summary_reflects_probe_metadata(self) -> None:
        from project_analysis.Auto.policy.contracts import ValidationSummary

        vr = type(
            "VR",
            (),
            {
                "syntax": "pass",
                "static": "pass",
                "semantic": "pass",
                "safe": True,
                "exploit_replay": "pass",
                "diff_consistency": "pass",
                "invariants": "not_run",
                "passed": True,
                "exploit_probe_results": [{"probe": "noop", "status": "pass"}],
            },
        )()
        vs = ValidationSummary.from_validation_results(vr)
        assert vs.syntax_passed is True
        assert vs.all_required_passed is True
