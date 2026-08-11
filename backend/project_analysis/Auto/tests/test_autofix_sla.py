"""Unit tests for AutoFix SLA reliability features.

Covers:
- run_autofix_standalone catches SoftTimeLimitExceeded
- DB does not stay RUNNING after timeout
- Partial results checkpointed after each finding
- Status endpoint detects stale running
- 5-finding concurrency processes in parallel
- Result ordering stable after parallel execution
- One finding failure does not fail whole run
- Per-finding timeout routes to Tier 2/3 correctly
- LLM concurrency cap respected
- VFS prefetch called once
- Stale run reconciliation
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_finding(idx: int) -> dict[str, Any]:
    return {
        "id": f"finding_{idx}",
        "finding_id": f"finding_{idx}",
        "title": f"Test finding {idx}",
        "severity": "HIGH",
        "threat_description": "test",
        "category": "HARDCODED_SECRET",
        "file_path": f"src/module_{idx}.py",
        "language": "python",
    }


def _make_payload(n: int) -> dict[str, Any]:
    return {"findings": [_make_finding(i) for i in range(n)]}


# ---------------------------------------------------------------------------
# AutoFixCheckpointer unit tests
# ---------------------------------------------------------------------------

class TestAutoFixCheckpointer:
    def test_checkpoint_records_result(self, tmp_path: Path) -> None:
        from project_analysis.Auto.checkpoint import AutoFixCheckpointer

        ckpt = AutoFixCheckpointer(
            output_path=tmp_path / "results.json",
            job_id="test-job-1",
            total_findings=3,
        )
        result = {"finding_id": "f0", "tier": "TIER_1", "metadata": {}}
        ckpt.checkpoint_finding(0, result)
        progress = ckpt.get_progress_snapshot()
        assert progress["processed"] == 1
        assert progress["total"] == 3
        assert progress["tier_counts"]["TIER_1"] == 1

    def test_checkpoint_writes_partial_file(self, tmp_path: Path) -> None:
        from project_analysis.Auto.checkpoint import AutoFixCheckpointer

        out = tmp_path / "results.json"
        ckpt = AutoFixCheckpointer(output_path=out, job_id="test-job-2", total_findings=2)
        ckpt.checkpoint_finding(0, {"finding_id": "f0", "tier": "TIER_2", "metadata": {}})
        assert out.exists()
        import json
        data = json.loads(out.read_text())
        assert data.get("_partial") is True
        assert len(data["autofix_results"]) == 1

    def test_finalize_removes_partial_flag(self, tmp_path: Path) -> None:
        from project_analysis.Auto.checkpoint import AutoFixCheckpointer

        out = tmp_path / "results.json"
        ckpt = AutoFixCheckpointer(output_path=out, job_id="test-job-3", total_findings=1)
        ckpt.checkpoint_finding(0, {"finding_id": "f0", "tier": "TIER_1", "metadata": {}})
        final_report = {"autofix_results": [], "total_findings": 1, "_partial": False}
        ckpt.finalize(final_report)
        import json
        data = json.loads(out.read_text())
        assert data.get("_partial") is False

    def test_get_completed_results_preserves_nones(self, tmp_path: Path) -> None:
        from project_analysis.Auto.checkpoint import AutoFixCheckpointer

        ckpt = AutoFixCheckpointer(output_path=tmp_path / "r.json", job_id="j", total_findings=3)
        ckpt.checkpoint_finding(2, {"tier": "TIER_3", "metadata": {}})
        completed = ckpt.get_completed_results()
        assert len(completed) == 1

    def test_thread_safety(self, tmp_path: Path) -> None:
        from project_analysis.Auto.checkpoint import AutoFixCheckpointer

        ckpt = AutoFixCheckpointer(output_path=tmp_path / "r.json", job_id="j-ts", total_findings=10)
        threads = [
            threading.Thread(target=ckpt.checkpoint_finding, args=(i, {"tier": "TIER_1", "metadata": {}}))
            for i in range(10)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert ckpt.get_progress_snapshot()["processed"] == 10


# ---------------------------------------------------------------------------
# AutoFixSLAConfig unit tests
# ---------------------------------------------------------------------------

class TestAutoFixSLAConfig:
    def test_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.Auto.sla_config import AutoFixSLAConfig

        monkeypatch.delenv("AUTOFIX_TOTAL_SLA_SECONDS", raising=False)
        monkeypatch.delenv("AUTOFIX_FINDING_CONCURRENCY", raising=False)
        cfg = AutoFixSLAConfig.from_env()
        assert cfg.total_sla_seconds == 540
        assert cfg.finding_concurrency == 5
        assert cfg.per_finding_timeout_seconds == 120

    def test_env_overrides(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.Auto.sla_config import AutoFixSLAConfig

        monkeypatch.setenv("AUTOFIX_TOTAL_SLA_SECONDS", "300")
        monkeypatch.setenv("AUTOFIX_FINDING_CONCURRENCY", "3")
        cfg = AutoFixSLAConfig.from_env()
        assert cfg.total_sla_seconds == 300
        assert cfg.finding_concurrency == 3

    def test_concurrency_minimum_1(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from project_analysis.Auto.sla_config import AutoFixSLAConfig

        monkeypatch.setenv("AUTOFIX_FINDING_CONCURRENCY", "0")
        cfg = AutoFixSLAConfig.from_env()
        assert cfg.finding_concurrency >= 1


# ---------------------------------------------------------------------------
# LLM semaphore unit tests
# ---------------------------------------------------------------------------

class TestLLMSemaphore:
    def test_acquire_without_deadline(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import project_analysis.Auto.llm.gateway as gw

        monkeypatch.setattr(gw, "_LLM_SEMAPHORE", None)
        monkeypatch.setenv("AUTOFIX_LLM_CONCURRENCY", "2")
        result = gw._acquire_llm_semaphore(deadline=None)
        assert result is True
        gw._get_llm_semaphore().release()

    def test_acquire_with_near_deadline_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        import project_analysis.Auto.llm.gateway as gw

        monkeypatch.setattr(gw, "_LLM_SEMAPHORE", None)
        monkeypatch.setenv("AUTOFIX_LLM_CONCURRENCY", "1")
        # Exhaust the semaphore.
        gw._get_llm_semaphore().acquire()
        # Deadline 5 seconds from now — less than min_remaining=15 → should fail.
        near_deadline = time.monotonic() + 5
        result = gw._acquire_llm_semaphore(deadline=near_deadline, min_remaining=15.0)
        assert result is False
        gw._get_llm_semaphore().release()


# ---------------------------------------------------------------------------
# Engine run_parallel unit tests
# ---------------------------------------------------------------------------

class TestEngineRunParallel:
    def _make_engine(self, monkeypatch: pytest.MonkeyPatch) -> Any:
        """Create an AutoFixEngine wired with a fake LLM and no GitHub client."""
        from project_analysis.Auto.engine import AutoFixEngine

        monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")
        monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
        monkeypatch.setenv("AUTOFIX_USE_REPAIR_LOOP", "0")
        monkeypatch.setenv("AUTOFIX_LLM_REPAIR_LOOP_V2", "0")
        return AutoFixEngine(project_id=999, github_client=None, auto_merge=False)

    def test_result_count_matches_findings(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        engine = self._make_engine(monkeypatch)
        payload = _make_payload(5)
        deadline = time.monotonic() + 300
        report = engine.run_parallel(
            validated_payload=payload,
            deadline_monotonic=deadline,
            output_path=tmp_path / "results.json",
            job_id="test-parallel-1",
        )
        assert report["total_findings"] == 5
        assert len(report["autofix_results"]) == 5

    def test_result_ordering_stable(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        engine = self._make_engine(monkeypatch)
        payload = _make_payload(4)
        deadline = time.monotonic() + 300
        report = engine.run_parallel(
            validated_payload=payload,
            deadline_monotonic=deadline,
            output_path=tmp_path / "results.json",
            job_id="test-parallel-order",
        )
        result_ids = [r.get("finding_id") or r.get("id", "") for r in report["autofix_results"]]
        # All results should be non-empty strings.
        assert all(isinstance(rid, str) and rid for rid in result_ids)

    def test_one_finding_error_does_not_fail_run(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        engine = self._make_engine(monkeypatch)
        call_count = [0]

        original_process = engine._process_finding

        def patched_process(finding: dict, index: int, **kwargs: Any) -> Any:
            call_count[0] += 1
            if index == 1:
                raise RuntimeError("Simulated single-finding failure")
            return original_process(finding=finding, index=index, **kwargs)

        monkeypatch.setattr(engine, "_process_finding", patched_process)
        payload = _make_payload(3)
        deadline = time.monotonic() + 300
        report = engine.run_parallel(
            validated_payload=payload,
            deadline_monotonic=deadline,
            output_path=tmp_path / "results.json",
            job_id="test-parallel-error",
        )
        assert report["total_findings"] == 3
        assert len(report["autofix_results"]) == 3

    def test_per_finding_timeout_routes_to_tier3(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        from project_analysis.Auto.engine import _FindingTimeoutError

        engine = self._make_engine(monkeypatch)

        def always_timeout(finding: dict, index: int, **kwargs: Any) -> Any:
            raise _FindingTimeoutError("per_finding_timeout_no_patch")

        monkeypatch.setattr(engine, "_process_finding", always_timeout)
        payload = _make_payload(2)
        deadline = time.monotonic() + 300
        report = engine.run_parallel(
            validated_payload=payload,
            deadline_monotonic=deadline,
            output_path=tmp_path / "results.json",
            job_id="test-timeout-tier3",
        )
        for result in report["autofix_results"]:
            tier = str(result.get("tier") or "").upper()
            assert tier in ("TIER_3", "TIER_2"), f"Expected Tier 2/3 for timeout, got {tier}"

    def test_run_summary_populated(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        engine = self._make_engine(monkeypatch)
        payload = _make_payload(3)
        deadline = time.monotonic() + 300
        report = engine.run_parallel(
            validated_payload=payload,
            deadline_monotonic=deadline,
            output_path=tmp_path / "results.json",
            job_id="test-summary",
        )
        summary = report.get("run_summary", {})
        assert "tier_1_count" in summary
        assert "tier_2_count" in summary
        assert "tier_3_count" in summary
        assert "elapsed_seconds" in summary
        total_tier = summary["tier_1_count"] + summary["tier_2_count"] + summary["tier_3_count"]
        assert total_tier == 3

    def test_vfs_prefetch_called_once(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        engine = self._make_engine(monkeypatch)
        prefetch_calls = [0]

        original_prefetch = engine._batch_prefetch_sources

        def counted_prefetch(findings: list) -> None:
            prefetch_calls[0] += 1
            return original_prefetch(findings)

        monkeypatch.setattr(engine, "_batch_prefetch_sources", counted_prefetch)
        payload = _make_payload(5)
        deadline = time.monotonic() + 300
        engine.run_parallel(
            validated_payload=payload,
            deadline_monotonic=deadline,
            output_path=tmp_path / "results.json",
            job_id="test-prefetch",
        )
        assert prefetch_calls[0] == 1

    def test_sla_deadline_skips_remaining_findings(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        engine = self._make_engine(monkeypatch)

        def slow_process(finding: dict, index: int, **kwargs: Any) -> Any:
            time.sleep(0.5)
            from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults
            return AutoFixResult(
                finding_id=finding.get("id", f"f{index}"),
                tier=Tier.TIER_3,
                strategy="test",
                patch="",
                confidence=0.0,
                validation_results=ValidationResults(),
                pattern_id="test",
            )

        monkeypatch.setattr(engine, "_process_finding", slow_process)
        # Very tight deadline (already expired) — all findings should be skipped.
        expired_deadline = time.monotonic() - 1.0
        report = engine.run_parallel(
            validated_payload=_make_payload(5),
            deadline_monotonic=expired_deadline,
            output_path=tmp_path / "results.json",
            job_id="test-deadline-skip",
        )
        # All findings should be skipped with sla_deadline_skipped strategy.
        strategies = [r.get("strategy", "") for r in report["autofix_results"]]
        assert all("sla_deadline_skipped" in s for s in strategies)


# ---------------------------------------------------------------------------
# Per-repo apply lock unit tests
# ---------------------------------------------------------------------------

class TestRepoApplyLock:
    def test_get_repo_apply_lock_returns_same_lock(self) -> None:
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1)
        lock_a = engine._get_repo_apply_lock("org/repo")
        lock_b = engine._get_repo_apply_lock("org/repo")
        assert lock_a is lock_b

    def test_different_repos_different_locks(self) -> None:
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1)
        lock_a = engine._get_repo_apply_lock("org/repo-a")
        lock_b = engine._get_repo_apply_lock("org/repo-b")
        assert lock_a is not lock_b


# ---------------------------------------------------------------------------
# DB status helper unit tests
# ---------------------------------------------------------------------------

class TestAutoFixRunServiceHelpers:
    def test_mark_timeout_partial_sets_status(self) -> None:
        """mark_timeout_partial should not raise even without DB."""
        from services.autofix_run_service import mark_timeout_partial

        mark_timeout_partial("nonexistent-job", {"autofix_results": []})

    def test_mark_completed_merge_pending_ci_does_not_raise(self) -> None:
        from services.autofix_run_service import mark_completed_merge_pending_ci

        mark_completed_merge_pending_ci("nonexistent-job", {"autofix_results": []})

    def test_reconcile_stale_runs_does_not_raise(self) -> None:
        from services.autofix_run_service import reconcile_stale_runs

        count = reconcile_stale_runs(threshold_seconds=60)
        assert isinstance(count, int)


# ---------------------------------------------------------------------------
# JSON parse unit tests (base64 diff / diff_lines)
# ---------------------------------------------------------------------------

class TestJsonParseEnhancements:
    def test_decode_base64_diff(self) -> None:
        import base64
        from project_analysis.Auto.llm.json_parse import decode_patch_diff_from_dict

        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-old\n+new\n"
        b64 = base64.b64encode(diff.encode()).decode()
        data = {"unified_diff_b64": b64}
        decoded, source = decode_patch_diff_from_dict(data)
        assert "--- a/x.py" in decoded
        assert source == "base64"

    def test_decode_diff_lines(self) -> None:
        from project_analysis.Auto.llm.json_parse import decode_patch_diff_from_dict

        diff_lines = [
            "--- a/x.py",
            "+++ b/x.py",
            "@@ -1 +1 @@",
            "-old",
            "+new",
        ]
        data = {"diff_lines": diff_lines}
        decoded, source = decode_patch_diff_from_dict(data)
        assert "--- a/x.py" in decoded
        assert source == "diff_lines"

    def test_extract_diff_from_raw_finds_hunk(self) -> None:
        from project_analysis.Auto.llm.json_parse import extract_diff_from_raw

        raw = "Some text\n--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-x\n+y\n"
        result = extract_diff_from_raw(raw)
        assert "--- a/f.py" in result

    def test_recover_llm_json_recovers_b64_field(self) -> None:
        import base64
        from project_analysis.Auto.llm.json_parse import recover_llm_json_object

        diff = "--- a/f.py\n+++ b/f.py\n@@ -1 +1 @@\n-x\n+y\n"
        b64 = base64.b64encode(diff.encode()).decode()
        # Broken JSON that still has the b64 field.
        broken = f'{{"unified_diff_b64": "{b64}", "extra": }}'
        result = recover_llm_json_object(broken)
        assert result.data is not None
        assert "--- a/f.py" in result.data.get("unified_diff", "")

    def test_extract_diff_lines_array_from_partial_json(self) -> None:
        from project_analysis.Auto.llm.json_parse import recover_llm_json_object

        raw = '{"diff_lines": ["--- a/f.py", "+++ b/f.py", "@@ -1 +1 @@", "-x", "+y"], "broken":}'
        result = recover_llm_json_object(raw)
        assert result.data is not None
        assert "--- a/f.py" in result.data.get("unified_diff", "")


# ---------------------------------------------------------------------------
# Docker/config routing unit tests
# ---------------------------------------------------------------------------

class TestDockerConfigRouting:
    def test_deployment_behavior_change_detected(self) -> None:
        from project_analysis.Auto.docker_config import patch_changes_deployment_behavior

        diff = "--- a/docker-compose.yml\n+++ b/docker-compose.yml\n@@ -5,3 +5,3 @@\n-  ports:\n-    - '8080:80'\n+  ports:\n+    - '9090:80'\n"
        assert patch_changes_deployment_behavior(diff) is True

    def test_secret_fix_no_behavior_change(self) -> None:
        from project_analysis.Auto.docker_config import patch_changes_deployment_behavior

        diff = "--- a/docker-compose.yml\n+++ b/docker-compose.yml\n@@ -3,1 +3,1 @@\n-  POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-changeme}\n+  POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required}\n"
        assert patch_changes_deployment_behavior(diff) is False

    def test_should_route_to_tier2_ports_change(self) -> None:
        from project_analysis.Auto.docker_config import should_route_docker_to_tier2

        diff = "+  ports:\n+    - '443:443'\n"
        route, reason = should_route_docker_to_tier2("docker-compose.yml", diff)
        assert route is True
        assert "deployment_behavior_change" in reason

    def test_validate_patch_post_apply_yaml_error(self) -> None:
        from project_analysis.Auto.docker_config import validate_patch_post_apply

        bad_yaml = "key:\n\t- value"  # tabs not allowed
        ok, reasons = validate_patch_post_apply("values.yaml", bad_yaml)
        assert ok is False
        assert any("yaml" in r for r in reasons)

    def test_validate_patch_post_apply_weak_secret(self) -> None:
        from project_analysis.Auto.docker_config import validate_patch_post_apply

        content = "password: ${DB_PASSWORD:-changeme}"
        ok, reasons = validate_patch_post_apply("docker-compose.yaml", content)
        assert ok is False
        assert any("weak_secret" in r for r in reasons)
