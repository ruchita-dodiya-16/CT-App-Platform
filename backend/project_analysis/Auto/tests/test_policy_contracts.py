"""Tests for policy/contracts.py — typed models.

Covers: construction, defaults, serialization, helpers, and immutability.
No LLM calls, no network calls, no file I/O.
"""

from __future__ import annotations

import dataclasses

import pytest

from project_analysis.Auto.models import ValidationResults
from project_analysis.Auto.policy.contracts import (
    ConfidenceAdjustment,
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    PolicyEvaluationContext,
    TierDecision,
    ValidationSummary,
)

# ---------------------------------------------------------------------------
# EvidenceSummary
# ---------------------------------------------------------------------------


class TestEvidenceSummary:
    def test_defaults(self) -> None:
        ev = EvidenceSummary()
        assert ev.has_tests is False
        assert ev.has_owner is False
        assert ev.is_hot_path is False
        assert ev.recent_incidents is False
        assert ev.dependencies == ()
        assert ev.source == "stub"
        assert ev.partial is True
        assert ev.unhealthy_sources == ()
        assert ev.metadata == {}

    def test_is_stub_true_by_default(self) -> None:
        assert EvidenceSummary().is_stub is True

    def test_is_stub_false_for_real_evidence(self) -> None:
        ev = EvidenceSummary(source="context_graph", partial=False)
        assert ev.is_stub is False

    def test_frozen(self) -> None:
        ev = EvidenceSummary()
        with pytest.raises((dataclasses.FrozenInstanceError, TypeError)):
            ev.has_tests = True  # type: ignore[misc]

    def test_to_dict_serializable(self) -> None:
        ev = EvidenceSummary(
            has_tests=True,
            has_owner=True,
            dependencies=("dep_a",),
            unhealthy_sources=("bad_db",),
            source="injected",
            partial=False,
        )
        d = ev.to_dict()
        assert d["has_tests"] is True
        assert d["has_owner"] is True
        assert d["dependencies"] == ["dep_a"]
        assert d["unhealthy_sources"] == ["bad_db"]
        assert d["source"] == "injected"
        assert d["partial"] is False

    def test_unhealthy_sources_field(self) -> None:
        ev = EvidenceSummary(unhealthy_sources=("src1", "src2"))
        assert len(ev.unhealthy_sources) == 2

    def test_re_export_from_llm_contracts(self) -> None:
        """EvidenceSummary imported from llm.contracts must be the same class."""
        from project_analysis.Auto.llm.contracts import EvidenceSummary as LLMEvidenceSummary

        assert EvidenceSummary is LLMEvidenceSummary


# ---------------------------------------------------------------------------
# ValidationSummary
# ---------------------------------------------------------------------------


class TestValidationSummary:
    def test_defaults(self) -> None:
        vs = ValidationSummary()
        assert vs.syntax_passed is False
        assert vs.static_passed is False
        assert vs.patch_safety_passed is False
        assert vs.exploit_replay_passed is True  # default True (not explicitly failed)
        assert vs.all_required_passed is False
        assert vs.warnings == ()
        assert vs.failures == ()

    def test_from_validation_results_passing(self) -> None:
        vr = ValidationResults(
            syntax="pass",
            static="pass",
            semantic="pass",
            safe=True,
            exploit_replay="pass",
            diff_consistency="pass",
        )
        vs = ValidationSummary.from_validation_results(vr)
        assert vs.syntax_passed is True
        assert vs.static_passed is True
        assert vs.semantic_passed is True
        assert vs.patch_safety_passed is True
        assert vs.exploit_replay_passed is True
        assert vs.exploit_replay_status == "pass"
        assert vs.all_required_passed is True

    def test_from_validation_results_failing_syntax(self) -> None:
        vr = ValidationResults(syntax="fail", static="pass", semantic="pass", safe=True)
        vs = ValidationSummary.from_validation_results(vr)
        assert vs.syntax_passed is False
        assert "syntax_failed" in vs.failures

    def test_from_validation_results_exploit_replay_fail(self) -> None:
        vr = ValidationResults(
            syntax="pass",
            static="pass",
            semantic="pass",
            safe=True,
            exploit_replay="fail",
        )
        vs = ValidationSummary.from_validation_results(vr)
        assert vs.exploit_replay_passed is False
        assert vs.exploit_replay_status == "fail"
        assert "exploit_replay_failed" in vs.failures

    def test_from_validation_results_none_is_safe(self) -> None:
        vs = ValidationSummary.from_validation_results(None)
        assert vs.syntax_passed is False  # safe defaults

    def test_exploit_replay_confidence_extracted(self) -> None:
        """exploit_replay_confidence is extracted from the optional exploit_validation arg."""

        class FakeEV:
            confidence = 0.75

        vr = ValidationResults(syntax="pass", static="pass", semantic="pass", safe=True)
        vs = ValidationSummary.from_validation_results(vr, exploit_validation=FakeEV())
        assert vs.exploit_replay_confidence == pytest.approx(0.75)

    def test_frozen(self) -> None:
        vs = ValidationSummary()
        with pytest.raises((dataclasses.FrozenInstanceError, TypeError)):
            vs.syntax_passed = True  # type: ignore[misc]


# ---------------------------------------------------------------------------
# FixCandidateSummary
# ---------------------------------------------------------------------------


class TestFixCandidateSummary:
    def test_defaults(self) -> None:
        cs = FixCandidateSummary()
        assert cs.source == "deterministic"
        assert cs.is_llm_generated is False
        assert cs.has_patch is True
        assert cs.files_touched == 1
        assert cs.diff_changed_lines is None

    def test_is_llm_generated_by_source(self) -> None:
        cs = FixCandidateSummary(source="llm")
        assert cs.is_llm_generated is True

    def test_is_llm_generated_by_generated_by(self) -> None:
        cs = FixCandidateSummary(source="deterministic", generated_by="llm")
        assert cs.is_llm_generated is True

    def test_has_patch_from_metadata(self) -> None:
        cs = FixCandidateSummary(metadata={"has_patch": False})
        assert cs.has_patch is False

    def test_from_existing_inputs_deterministic(self) -> None:
        from project_analysis.Auto.models import FixPattern, FixType, MatchConditions, ValidationRules

        pattern = FixPattern(
            id="test_pattern",
            match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
            fix_type=FixType.DETERMINISTIC,
            language="python",
            codemod_function=None,
            validation_rules=ValidationRules(),
            confidence_base=0.88,
        )
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new"
        cs = FixCandidateSummary.from_existing_inputs(
            pattern=pattern,
            diff=diff,
            ai_assisted=False,
            has_patch=True,
        )
        assert cs.source == "deterministic"
        assert cs.is_llm_generated is False
        assert cs.base_pattern_confidence == pytest.approx(0.88)
        assert cs.diff_changed_lines == 2
        assert cs.has_patch is True

    def test_from_existing_inputs_ai_assisted(self) -> None:
        from project_analysis.Auto.models import FixPattern, FixType, MatchConditions, ValidationRules

        pattern = FixPattern(
            id="test_ai",
            match_conditions=MatchConditions(title_keywords=("x",), archetypes=("y",)),
            fix_type=FixType.DETERMINISTIC,
            language="python",
            codemod_function=None,
            validation_rules=ValidationRules(),
            confidence_base=0.88,
        )
        cs = FixCandidateSummary.from_existing_inputs(
            pattern=pattern,
            ai_assisted=True,
            has_patch=True,
        )
        assert cs.source == "llm"
        assert cs.generated_by == "llm"
        assert cs.is_llm_generated is True

    def test_from_existing_inputs_never_crashes(self) -> None:
        cs = FixCandidateSummary.from_existing_inputs(pattern=None)
        assert cs.source in ("deterministic", "llm", "codemod", "unknown")

    def test_diff_line_count(self) -> None:
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1,3 +1,3 @@\n context\n-removed\n+added\n context2"
        n = FixCandidateSummary._count_diff_lines(diff)
        assert n == 2  # -removed and +added, excludes --- +++ @@


# ---------------------------------------------------------------------------
# ConfidenceDecision
# ---------------------------------------------------------------------------


class TestConfidenceDecision:
    def test_to_dict(self) -> None:
        adj = ConfidenceAdjustment("test_adj", 0.05, "reason_x")
        cd = ConfidenceDecision(
            score=0.92,
            base_score=0.88,
            adjustments=(adj,),
            reasons=("reason_x",),
            capped_by=(),
        )
        d = cd.to_dict()
        assert d["score"] == pytest.approx(0.92)
        assert d["base_score"] == pytest.approx(0.88)
        assert len(d["adjustments"]) == 1
        assert d["adjustments"][0]["name"] == "test_adj"
        assert d["adjustments"][0]["delta"] == pytest.approx(0.05)
        assert d["reasons"] == ["reason_x"]
        assert d["capped_by"] == []

    def test_frozen(self) -> None:
        cd = ConfidenceDecision(score=0.5, base_score=0.5)
        with pytest.raises((dataclasses.FrozenInstanceError, TypeError)):
            cd.score = 0.9  # type: ignore[misc]


# ---------------------------------------------------------------------------
# TierDecision
# ---------------------------------------------------------------------------


class TestTierDecision:
    def test_to_dict(self) -> None:
        td = TierDecision(
            tier="TIER_1",
            reasons=("tier1_requirements_satisfied",),
            confidence_score=0.95,
            required_human_review=False,
        )
        d = td.to_dict()
        assert d["tier"] == "TIER_1"
        assert d["reasons"] == ["tier1_requirements_satisfied"]
        assert d["confidence_score"] == pytest.approx(0.95)
        assert d["required_human_review"] is False

    def test_frozen(self) -> None:
        td = TierDecision(tier="TIER_2")
        with pytest.raises((dataclasses.FrozenInstanceError, TypeError)):
            td.tier = "TIER_1"  # type: ignore[misc]


# ---------------------------------------------------------------------------
# PolicyEvaluationContext
# ---------------------------------------------------------------------------


class TestPolicyEvaluationContext:
    def test_not_frozen(self) -> None:
        ctx = PolicyEvaluationContext()
        ctx.confidence = ConfidenceDecision(score=0.5, base_score=0.5)
        assert ctx.confidence.score == pytest.approx(0.5)

    def test_default_evidence_is_stub(self) -> None:
        ctx = PolicyEvaluationContext()
        assert ctx.evidence.is_stub is True


# ---------------------------------------------------------------------------
# Static assertion: no KG / Context Graph imports in D2 modules
# ---------------------------------------------------------------------------


class TestNoKGImportsInD2Modules:
    """D2 runtime modules must never import the Context Graph / KG directly.

    Evidence is injected via EvidenceSummary at call sites; D2 code must
    remain graph-free so it works without the Context Graph installed.
    """

    _FORBIDDEN_PATTERNS = (
        "from kg ",
        "import kg",
        "from knowledge_graph",
        "import knowledge_graph",
        "from context_graph",
        "import context_graph",
    )

    _D2_DIRS = (
        "codemods",
        "validators",
        "llm",
        "policy",
    )

    def _d2_python_files(self) -> list[str]:
        import os
        from pathlib import Path

        auto_dir = Path(__file__).parent.parent
        files = []
        for d in self._D2_DIRS:
            subdir = auto_dir / d
            if subdir.is_dir():
                for root, _dirs, fnames in os.walk(str(subdir)):
                    for fname in fnames:
                        if fname.endswith(".py") and not fname.startswith("test_"):
                            files.append(os.path.join(root, fname))
        return files

    def test_no_kg_imports_in_d2_runtime_modules(self) -> None:
        violations: list[str] = []
        for fpath in self._d2_python_files():
            try:
                content = open(fpath, encoding="utf-8").read()
            except OSError:
                continue
            for pattern in self._FORBIDDEN_PATTERNS:
                if pattern in content:
                    violations.append(f"{fpath}: contains '{pattern}'")

        assert not violations, "Forbidden KG/Context Graph imports found in D2 runtime modules:\n" + "\n".join(
            violations
        )
