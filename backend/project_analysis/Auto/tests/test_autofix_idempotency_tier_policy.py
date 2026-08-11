"""Tests for AutoFix idempotency, branch naming, repair feedback, and tier policy."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.applier.github_api_applier import GitHubAPIApplier
from project_analysis.Auto.apply_idempotency import resolve_tier1_apply_target
from project_analysis.Auto.branch_naming import (
    build_legacy_tier1_branch_name,
    build_tier1_branch_name,
    compute_patch_hash,
    parse_autofix_branch,
)
from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.llm.repair_loop_v2 import (
    _build_structured_repair_feedback,
    _passes_deterministic_guard,
    run_repair_loop_v2,
)
from project_analysis.Auto.models import Tier, ValidationResults
from project_analysis.Auto.policy.contracts import (
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    ValidationSummary,
)
from project_analysis.Auto.policy import reasons as R
from project_analysis.Auto.policy.evaluator import assign_tier_v2
from project_analysis.Auto.pr_metadata import (
    build_autofix_metadata_block,
    parse_autofix_metadata_from_body,
    verify_existing_pr_identity,
)
from project_analysis.Auto.tests.e2e_fakes.fake_github import FakeGitHubClient
from project_analysis.Auto.llm.fake_gateway import FakeLLMGateway, patch_response


_GOOD_DIFF = """\
--- a/app.py
+++ b/app.py
@@ -1,3 +1,3 @@
 def run():
-    eval(user_input)
+    import ast
+    ast.literal_eval(user_input)
"""

_OTHER_DIFF = """\
--- a/app.py
+++ b/app.py
@@ -1,3 +1,3 @@
 def run():
-    eval(user_input)
+    safe_eval(user_input)
"""

_ORIGINAL = "def run():\n    eval(user_input)\n"


class TestBranchNaming:
    def test_same_patch_same_hash_branch(self) -> None:
        h1 = compute_patch_hash(_GOOD_DIFF)
        h2 = compute_patch_hash(_GOOD_DIFF)
        assert h1 == h2
        b1 = build_tier1_branch_name(run_id="job1", finding_id="finding_6", diff=_GOOD_DIFF)
        b2 = build_tier1_branch_name(run_id="job1", finding_id="finding_6", diff=_GOOD_DIFF)
        assert b1 == b2
        assert b1.endswith(f"/{h1}")

    def test_different_patch_different_hash_branch(self) -> None:
        b1 = build_tier1_branch_name(run_id="job1", finding_id="finding_6", diff=_GOOD_DIFF)
        b2 = build_tier1_branch_name(run_id="job1", finding_id="finding_6", diff=_OTHER_DIFF)
        assert b1 != b2

    def test_new_patch_does_not_collide_with_old_branch_format(self) -> None:
        legacy = build_legacy_tier1_branch_name(run_id="job1", finding_id="finding_6")
        hashed = build_tier1_branch_name(run_id="job1", finding_id="finding_6", diff=_GOOD_DIFF)
        assert legacy != hashed
        parsed = parse_autofix_branch(hashed)
        assert parsed["format"] == "hash"
        assert parsed["patch_hash"] == compute_patch_hash(_GOOD_DIFF)


class TestPRMetadata:
    def test_metadata_roundtrip(self) -> None:
        block = build_autofix_metadata_block(
            job_id="01293a9d",
            finding_id="finding_6",
            patch_hash="a91c22ef",
        )
        body = f"{block}\n\n## AutoFix"
        meta = parse_autofix_metadata_from_body(body)
        assert meta["job_id"] == "01293a9d"
        assert meta["finding_id"] == "finding_6"
        assert meta["patch_hash"] == "a91c22ef"

    def test_verify_metadata_match(self) -> None:
        block = build_autofix_metadata_block(
            job_id="job1",
            finding_id="finding_6",
            patch_hash=compute_patch_hash(_GOOD_DIFF),
        )
        ok, reason, can_merge = verify_existing_pr_identity(
            pr_body=block,
            pr_title="AutoFix: test",
            branch_name=build_tier1_branch_name(run_id="job1", finding_id="finding_6", diff=_GOOD_DIFF),
            expected_job_id="job1",
            expected_finding_id="finding_6",
            expected_patch_hash=compute_patch_hash(_GOOD_DIFF),
            expected_base_branch="main",
            diff=_GOOD_DIFF,
            pr_base_branch="main",
        )
        assert ok and can_merge
        assert reason == "same_job_finding_patch"

    def test_verify_metadata_mismatch(self) -> None:
        block = build_autofix_metadata_block(
            job_id="job1",
            finding_id="finding_6",
            patch_hash="deadbeef",
        )
        ok, reason, can_merge = verify_existing_pr_identity(
            pr_body=block,
            pr_title="AutoFix: test",
            branch_name="autofix/job1/finding_6/deadbeef",
            expected_job_id="job1",
            expected_finding_id="finding_6",
            expected_patch_hash=compute_patch_hash(_GOOD_DIFF),
            expected_base_branch="main",
            diff=_GOOD_DIFF,
        )
        assert not ok and not can_merge
        assert reason == "patch_hash_or_finding_mismatch"


class TestIdempotencyApply:
    def test_tier1_reuses_verified_existing_pr(self) -> None:
        gh = FakeGitHubClient()
        run_id = "01293a9d96b9435bb1a3b6da966653c9"
        finding_id = "finding_6"
        legacy = build_legacy_tier1_branch_name(run_id=run_id, finding_id=finding_id)
        meta = build_autofix_metadata_block(
            job_id=run_id,
            finding_id=finding_id,
            patch_hash=compute_patch_hash(_GOOD_DIFF),
        )
        gh.create_pr(legacy, "main", "AutoFix: test", meta)

        resolution = resolve_tier1_apply_target(
            gh,
            run_id=run_id,
            finding_id=finding_id,
            diff=_GOOD_DIFF,
        )
        assert resolution["apply_status"] == "already_exists_reusable"
        assert resolution["can_auto_merge_existing"] is True
        assert resolution["idempotency_reason"] in {
            "same_job_finding_patch",
            "legacy_branch_same_job_finding",
            "branch_patch_hash_match",
        }

    def test_mismatch_on_legacy_branch_recommends_hash_branch(self) -> None:
        gh = FakeGitHubClient()
        run_id = "job1"
        finding_id = "finding_6"
        legacy = build_legacy_tier1_branch_name(run_id=run_id, finding_id=finding_id)
        other_meta = build_autofix_metadata_block(
            job_id=run_id,
            finding_id=finding_id,
            patch_hash="00000000",
        )
        gh.create_pr(legacy, "main", "AutoFix: old", other_meta)

        resolution = resolve_tier1_apply_target(
            gh,
            run_id=run_id,
            finding_id=finding_id,
            diff=_GOOD_DIFF,
        )
        assert resolution["apply_status"] == "already_exists_mismatch"
        assert resolution["can_auto_merge_existing"] is False

    def test_github_api_applier_reuses_existing_pr(self, tmp_path) -> None:
        gh = FakeGitHubClient()
        run_id = "job1"
        finding_id = "finding_8"
        legacy = build_legacy_tier1_branch_name(run_id=run_id, finding_id=finding_id)
        meta = build_autofix_metadata_block(
            job_id=run_id,
            finding_id=finding_id,
            patch_hash=compute_patch_hash(_GOOD_DIFF),
        )
        gh.create_pr(legacy, "main", "AutoFix: test", meta)

        f = tmp_path / "app.py"
        f.write_text(_ORIGINAL, encoding="utf-8")
        applier = GitHubAPIApplier(gh)
        result = applier.apply_and_open_pr(
            branch_name=build_tier1_branch_name(run_id=run_id, finding_id=finding_id, diff=_GOOD_DIFF),
            file_path=f,
            finding={"title": "test"},
            validation=ValidationResults(syntax="pass", static="pass", semantic="pass", safe="pass"),
            confidence=0.9,
            finding_id=finding_id,
            run_id=run_id,
            diff=_GOOD_DIFF,
            file_content="def run():\n    import ast\n    ast.literal_eval(user_input)\n",
            repo_relative_path="app.py",
        )
        assert result["apply_status"] == "already_exists_reusable"
        assert result["can_auto_merge_existing"] is True
        assert gh.pr_count() == 1


class TestEngineTier1ExistingPR:
    def test_tier1_not_downgraded_for_reusable_existing_pr(self) -> None:
        engine = AutoFixEngine(project_id=1, run_id="job1", auto_merge=False)
        gh = FakeGitHubClient()
        engine._github_client = gh

        run_id = "job1"
        finding_id = "finding_10"
        legacy = build_legacy_tier1_branch_name(run_id=run_id, finding_id=finding_id)
        meta = build_autofix_metadata_block(
            job_id=run_id,
            finding_id=finding_id,
            patch_hash=compute_patch_hash(_GOOD_DIFF),
        )
        gh.create_pr(legacy, "main", "AutoFix: test", meta)

        validation = ValidationResults(syntax="pass", static="pass", semantic="pass", safe="pass")

        class _Patch:
            diff = _GOOD_DIFF
            original_code = _ORIGINAL
            modified_code = "def run():\n    import ast\n    ast.literal_eval(user_input)\n"
            success = True
            metadata: dict = {}

        with patch.object(engine, "_resolve_apply_path", return_value=__import__("pathlib").Path("/tmp/x.py")):
            with patch.object(engine, "_detect_repo_root", return_value=None):
                with patch.object(engine, "_apply_patch_with_fallbacks") as mock_apply:
                    mock_apply.return_value = MagicMock(
                        success=True,
                        original_content=_ORIGINAL,
                        modified_content="def run():\n    import ast\n    ast.literal_eval(user_input)\n",
                        metadata={},
                    )
                    with patch.object(engine, "_rollback_file"):
                        result = engine._auto_apply_tier1_if_allowed(
                            finding_id=finding_id,
                            finding={"title": "t"},
                            pattern_id="p",
                            tier=Tier.TIER_1,
                            patch_result=_Patch(),
                            confidence=0.9,
                            validation=validation,
                            strategy="test",
                            source_file=__import__("pathlib").Path("/tmp/x.py"),
                        )
        assert result.tier == Tier.TIER_1
        assert result.strategy == "tier1_existing_pr_reused"
        assert result.metadata.get("apply_status") == "already_exists_reusable"


class TestRepairLoopValidatorFeedback:
    def test_syntax_failure_blocks_simulation(self) -> None:
        det: dict = {}
        bad_diff = """\
--- a/x.py
+++ b/x.py
@@ -1 +1,2 @@
 x = 1
+def broken(:
"""
        with patch("project_analysis.Auto.validators.syntax.run_syntax_validation", return_value=False):
            ok = _passes_deterministic_guard(
                diff=bad_diff,
                source_code="x = 1\n",
                language="python",
                validate_fn=None,
                finding={},
                det_checks_out=det,
            )
        assert not ok
        assert det.get("failure") == "syntax_check_failed"

    def test_static_failure_passed_to_feedback(self) -> None:
        det = {"failure": "static_validation_failed", "static": "fail"}
        feedback = _build_structured_repair_feedback(det, previous_patch=_GOOD_DIFF)
        data = json.loads(feedback)
        assert data["failed_gate"] == "static"
        assert "previous_patch" in data

    def test_static_failure_retries_without_simulation(self) -> None:
        calls: list[str] = []

        def validate_fn(_lang, _orig, _mod, _diff, _finding):
            calls.append("validate")
            vr = ValidationResults(syntax="pass", static="fail", semantic="pass", safe="pass")
            return vr, MagicMock(status="BLOCKED")

        gw = FakeLLMGateway(
            scripted_responses=[
                patch_response(_GOOD_DIFF),
                patch_response(_GOOD_DIFF),
            ]
        )
        result = run_repair_loop_v2(
            finding={"id": "f1", "title": "t"},
            source_code=_ORIGINAL,
            source_file=None,
            language="python",
            gateway=gw,
            validate_fn=validate_fn,
            max_cycles=2,
        )
        assert calls  # validate_fn invoked
        assert all(c["purpose"] == "patch_agent" for c in gw.complete_json_calls)
        assert not any(c["purpose"] == "simulation_agent" for c in gw.complete_json_calls)


class TestTierPolicy:
    def _candidate(self, **kwargs) -> FixCandidateSummary:
        return FixCandidateSummary(
            source=kwargs.get("source", "deterministic"),
            generated_by=kwargs.get("generated_by", "deterministic"),
            base_pattern_confidence=0.9,
            diff_changed_lines=5,
            files_touched=1,
            metadata={
                "has_patch": True,
                "exploit_type": kwargs.get("exploit_type", ""),
                "exploit_status": "BLOCKED",
                **kwargs.get("metadata", {}),
            },
        )

    def _validation(self, **kwargs) -> ValidationSummary:
        return ValidationSummary(
            syntax_passed=kwargs.get("syntax_passed", True),
            static_passed=kwargs.get("static_passed", True),
            semantic_passed=kwargs.get("semantic_passed", True),
            patch_safety_passed=True,
            exploit_replay_passed=True,
            exploit_replay_status="pass",
            invariants_passed=True,
            diff_consistency_passed=True,
            all_required_passed=kwargs.get("all_required_passed", True),
        )

    def _high_conf(self) -> ConfidenceDecision:
        return ConfidenceDecision(score=0.95, base_score=0.92, adjustments=(), reasons=(), capped_by=())

    def test_full_pass_is_tier1(self) -> None:
        decision = assign_tier_v2(
            self._candidate(),
            self._validation(),
            EvidenceSummary(),
            self._high_conf(),
        )
        assert decision.tier == "TIER_1"

    def test_syntax_fail_is_tier3(self) -> None:
        decision = assign_tier_v2(
            self._candidate(),
            self._validation(syntax_passed=False, all_required_passed=False),
            EvidenceSummary(),
            self._high_conf(),
        )
        assert decision.tier == "TIER_3"

    def test_static_fail_is_tier2_not_tier3(self) -> None:
        decision = assign_tier_v2(
            self._candidate(),
            self._validation(static_passed=False, all_required_passed=False),
            EvidenceSummary(),
            self._high_conf(),
        )
        assert decision.tier == "TIER_2"
        assert R.STATIC_VALIDATION_FAILED in decision.reasons

    def test_uncertain_simulation_is_tier2(self) -> None:
        c = self._candidate(source="llm", generated_by="llm")
        c.metadata["simulation_passed"] = False
        c.metadata["simulation_confidence"] = 0.55
        with patch("project_analysis.Auto.policy.evaluator.enable_llm_tier1", return_value=True):
            decision = assign_tier_v2(
                c,
                self._validation(),
                EvidenceSummary(),
                ConfidenceDecision(score=0.75, base_score=0.75, adjustments=(), reasons=(), capped_by=()),
            )
        assert decision.tier == "TIER_2"

    def test_tier2_never_auto_merges_via_engine_gate(self) -> None:
        engine = AutoFixEngine(project_id=1, auto_merge=True)
        eligible, blockers = engine._compute_auto_merge_eligibility(
            tier=Tier.TIER_2,
            validation=ValidationResults(syntax="pass", static="pass", semantic="pass", safe="pass"),
            patch_source="llm",
            simulation_result=None,
            diff=_GOOD_DIFF,
            ci_status="pass",
        )
        assert not eligible
        assert blockers
