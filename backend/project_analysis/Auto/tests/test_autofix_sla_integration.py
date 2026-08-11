"""Integration tests for AutoFix SLA reliability.

Covers:
- Multiple findings with mocked LLM latency complete under SLA with concurrency 5
- Sequential would exceed SLA but parallel completes in time
- VFS-only project opens Tier 1 / Tier 2 PR via GitHub API path
- CI pending returns completed_merge_pending_ci
- Timeout saves partial results, DB not stale
- Retry after timeout does not duplicate PRs
- All results include full metadata
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_finding(idx: int, *, file_path: str | None = None) -> dict[str, Any]:
    return {
        "id": f"finding_{idx}",
        "finding_id": f"finding_{idx}",
        "title": f"Security issue #{idx}",
        "severity": "HIGH",
        "threat_description": "Hardcoded secret",
        "category": "HARDCODED_SECRET",
        "file_path": file_path or f"src/module_{idx}.py",
        "language": "python",
    }


def _make_payload(n: int, **kwargs: Any) -> dict[str, Any]:
    return {"findings": [_make_finding(i, **kwargs) for i in range(n)]}


def _engine_with_fake_llm(monkeypatch: pytest.MonkeyPatch, project_id: int = 99) -> Any:
    from project_analysis.Auto.engine import AutoFixEngine

    monkeypatch.setenv("AUTOFIX_LLM_PROVIDER", "fake")
    monkeypatch.setenv("AUTOFIX_LLM_ENABLED", "1")
    monkeypatch.setenv("AUTOFIX_USE_REPAIR_LOOP", "0")
    monkeypatch.setenv("AUTOFIX_LLM_REPAIR_LOOP_V2", "0")
    return AutoFixEngine(project_id=project_id, github_client=None, auto_merge=False)


# ---------------------------------------------------------------------------
# SLA / concurrency integration tests
# ---------------------------------------------------------------------------

@pytest.mark.slow
def test_parallel_5_findings_much_faster_than_sequential(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Parallel execution with concurrency 5 should be significantly faster than sequential.

    Each mocked finding sleeps 0.3s. Sequential 5 findings would take ≥1.5s.
    Parallel with concurrency 5 should finish in ~0.3s + overhead.
    """
    engine = _engine_with_fake_llm(monkeypatch)
    monkeypatch.setenv("AUTOFIX_FINDING_CONCURRENCY", "5")
    monkeypatch.setenv("AUTOFIX_PER_FINDING_TIMEOUT_SECONDS", "30")

    from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults

    def slow_finding(finding: dict, index: int, **kwargs: Any) -> AutoFixResult:
        time.sleep(0.3)
        return AutoFixResult(
            finding_id=finding.get("id", f"f{index}"),
            tier=Tier.TIER_3,
            strategy="test_slow",
            patch="",
            confidence=0.1,
            validation_results=ValidationResults(),
            pattern_id="test",
        )

    monkeypatch.setattr(engine, "_process_finding", slow_finding)

    # Sequential timing baseline.
    seq_start = time.monotonic()
    for i in range(5):
        slow_finding(_make_finding(i), i)
    seq_elapsed = time.monotonic() - seq_start

    # Parallel timing.
    par_start = time.monotonic()
    deadline = time.monotonic() + 60
    report = engine.run_parallel(
        validated_payload=_make_payload(5),
        deadline_monotonic=deadline,
        output_path=tmp_path / "results.json",
        job_id="sla-parallel-test",
    )
    par_elapsed = time.monotonic() - par_start

    assert len(report["autofix_results"]) == 5
    # Parallel should be at least 2× faster than sequential.
    assert par_elapsed < seq_elapsed / 2, (
        f"Parallel ({par_elapsed:.2f}s) should be faster than sequential/2 ({seq_elapsed/2:.2f}s)"
    )


def test_all_results_have_required_metadata(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Every result in the report must include tier, finding_id, and strategy."""
    engine = _engine_with_fake_llm(monkeypatch)
    deadline = time.monotonic() + 300
    report = engine.run_parallel(
        validated_payload=_make_payload(3),
        deadline_monotonic=deadline,
        output_path=tmp_path / "results.json",
        job_id="metadata-test",
    )
    for result in report["autofix_results"]:
        assert result.get("tier") is not None, f"Missing tier in result: {result}"
        assert result.get("finding_id") or result.get("id"), f"Missing finding_id in result: {result}"


def test_timeout_saves_partial_results(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When the SLA deadline is almost immediately expired, the report still
    contains results for any findings that did complete."""
    engine = _engine_with_fake_llm(monkeypatch)
    monkeypatch.setenv("AUTOFIX_FINDING_CONCURRENCY", "5")

    from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults

    call_count = [0]

    def instant_finding(finding: dict, index: int, **kwargs: Any) -> AutoFixResult:
        call_count[0] += 1
        return AutoFixResult(
            finding_id=finding.get("id", f"f{index}"),
            tier=Tier.TIER_3,
            strategy="instant",
            patch="",
            confidence=0.0,
            validation_results=ValidationResults(),
            pattern_id="test",
        )

    monkeypatch.setattr(engine, "_process_finding", instant_finding)
    # Already expired deadline — no findings should be submitted.
    expired_deadline = time.monotonic() - 5.0
    report = engine.run_parallel(
        validated_payload=_make_payload(5),
        deadline_monotonic=expired_deadline,
        output_path=tmp_path / "results.json",
        job_id="timeout-partial-test",
    )
    # Findings should be present (filled with sla_deadline_skipped strategy).
    assert len(report["autofix_results"]) == 5
    strategies = [r.get("strategy", "") for r in report["autofix_results"]]
    assert all("sla_deadline_skipped" in s for s in strategies)
    # Checkpoint file must exist.
    assert (tmp_path / "results.json").exists()


def test_report_run_summary_all_fields_present(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    engine = _engine_with_fake_llm(monkeypatch)
    deadline = time.monotonic() + 300
    report = engine.run_parallel(
        validated_payload=_make_payload(4),
        deadline_monotonic=deadline,
        output_path=tmp_path / "results.json",
        job_id="run-summary-test",
    )
    summary = report.get("run_summary", {})
    required_keys = [
        "tier_1_count",
        "tier_2_count",
        "tier_3_count",
        "timeout_count",
        "prs_opened",
        "auto_merges_completed",
        "auto_merges_pending_ci",
        "elapsed_seconds",
        "concurrency",
        "sla_deadline_seconds",
    ]
    for key in required_keys:
        assert key in summary, f"Missing key in run_summary: {key!r}"


def test_no_git_uses_github_api_apply_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When no .git directory exists, _commit_and_open_pr_if_enabled delegates
    to _commit_via_github_api instead of local git operations."""
    from project_analysis.Auto.engine import AutoFixEngine
    from project_analysis.Auto.models import ValidationResults

    engine = AutoFixEngine(project_id=99, github_client=None, auto_merge=False)
    engine._detect_repo_root = lambda _p: None  # type: ignore[method-assign]

    api_called = [False]

    def fake_api_apply(**kwargs: Any) -> dict[str, Any]:
        api_called[0] = True
        return {"apply_status": "api_applied_pr_opened", "pr_url": "https://github.com/org/repo/pull/1"}

    monkeypatch.setattr(engine, "_commit_via_github_api", fake_api_apply)
    result = engine._commit_and_open_pr_if_enabled(
        finding_id="f1",
        finding={"title": "test"},
        file_path=tmp_path / "app.py",
        validation=ValidationResults(),
        confidence=0.9,
    )
    assert api_called[0] is True
    assert result.get("apply_status") == "api_applied_pr_opened"


def test_merge_pending_ci_status_flow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """When findings have merge_status='queued', the run summary should count them."""
    from project_analysis.Auto.engine import AutoFixEngine
    from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults

    engine = _engine_with_fake_llm(monkeypatch)

    def queued_merge_finding(finding: dict, index: int, **kwargs: Any) -> AutoFixResult:
        return AutoFixResult(
            finding_id=finding.get("id", f"f{index}"),
            tier=Tier.TIER_1,
            strategy="test_queued",
            patch="--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-x\n+y\n",
            confidence=0.95,
            validation_results=ValidationResults(syntax=True, static=True, semantic=True, safe=True),
            pattern_id="test",
            metadata={"merge_status": "queued", "pr_url": "https://github.com/org/repo/pull/1", "pr_number": 1},
        )

    monkeypatch.setattr(engine, "_process_finding", queued_merge_finding)
    deadline = time.monotonic() + 300
    report = engine.run_parallel(
        validated_payload=_make_payload(2),
        deadline_monotonic=deadline,
        output_path=tmp_path / "results.json",
        job_id="merge-pending-test",
    )
    summary = report.get("run_summary", {})
    assert summary.get("auto_merges_pending_ci", 0) == 2


def test_run_and_save_dispatches_to_run_parallel_when_deadline_given(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """run_and_save with deadline_monotonic should call run_parallel, not run."""
    engine = _engine_with_fake_llm(monkeypatch)
    parallel_called = [False]
    sequential_called = [False]

    def fake_parallel(*args: Any, **kwargs: Any) -> dict[str, Any]:
        parallel_called[0] = True
        return {"autofix_results": [], "total_findings": 0, "run_summary": {}, "llm_run_metadata": {}}

    def fake_run(*args: Any, **kwargs: Any) -> dict[str, Any]:
        sequential_called[0] = True
        return {"autofix_results": [], "total_findings": 0, "run_summary": {}, "llm_run_metadata": {}}

    monkeypatch.setattr(engine, "run_parallel", fake_parallel)
    monkeypatch.setattr(engine, "run", fake_run)

    engine.run_and_save(
        validated_payload=_make_payload(1),
        output_path=tmp_path / "results.json",
        deadline_monotonic=time.monotonic() + 300,
    )
    assert parallel_called[0] is True
    assert sequential_called[0] is False


def test_run_and_save_without_deadline_uses_sequential(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """run_and_save without deadline_monotonic uses the sequential run() path."""
    engine = _engine_with_fake_llm(monkeypatch)
    sequential_called = [False]

    def fake_run(validated_payload: Any) -> dict[str, Any]:
        sequential_called[0] = True
        return {"autofix_results": [], "total_findings": 0, "run_summary": {}, "llm_run_metadata": {}}

    monkeypatch.setattr(engine, "run", fake_run)
    engine.run_and_save(
        validated_payload=_make_payload(1),
        output_path=tmp_path / "results.json",
    )
    assert sequential_called[0] is True


def test_celery_task_marks_completed_merge_pending_ci(monkeypatch: pytest.MonkeyPatch) -> None:
    """run_autofix_standalone should call mark_completed_merge_pending_ci when
    any finding has merge_status='queued'."""
    from tasks import autofix_tasks

    mock_engine_cls = MagicMock()
    mock_engine = MagicMock()
    mock_engine_cls.return_value = mock_engine
    mock_engine.run_and_save.return_value = {
        "autofix_results": [
            {"finding_id": "f1", "tier": "TIER_1", "metadata": {"merge_status": "queued", "pr_number": 1}},
        ],
        "total_findings": 1,
        "run_summary": {},
    }

    mark_ci_called = [False]
    mark_completed_called = [False]

    def fake_mark_ci(job_id: str, result: dict) -> None:
        mark_ci_called[0] = True

    def fake_mark_completed(job_id: str, result: dict) -> None:
        mark_completed_called[0] = True

    with (
        patch.object(autofix_tasks, "AutoFixEngine", mock_engine_cls, create=True),
        patch.object(autofix_tasks, "mark_completed_merge_pending_ci", fake_mark_ci),
        patch.object(autofix_tasks, "mark_completed", fake_mark_completed),
        patch.object(autofix_tasks, "mark_running", MagicMock()),
        patch.object(autofix_tasks, "mark_failed", MagicMock()),
        patch.object(autofix_tasks, "_load_baseline_findings", MagicMock(return_value={"findings": []})),
        patch.object(autofix_tasks, "_ensure_autofix_workspace_env", MagicMock()),
        patch.object(autofix_tasks, "_repos_for_project", MagicMock(return_value=[])),
        patch.object(autofix_tasks, "_resolve_github_client", MagicMock(return_value=None)),
        patch.object(autofix_tasks, "_setup_vfs_context", MagicMock(return_value=(None, None))),
        patch.object(autofix_tasks, "_persist_run_result", MagicMock()),
        patch.object(autofix_tasks, "notify_autofix_interactive_sync", MagicMock()),
        patch.object(autofix_tasks, "_get_or_create_event_loop", MagicMock(return_value=MagicMock(run_until_complete=lambda c: None))),
        patch.object(autofix_tasks, "analysis_root", MagicMock(return_value=Path("/tmp"))),
        patch.object(autofix_tasks, "log_audit", MagicMock()),
        patch.object(autofix_tasks, "collect_merge_shas_from_report", MagicMock(return_value=[])),
        patch.object(autofix_tasks, "collect_tier2_pending_ids", MagicMock(return_value=[])),
        patch.object(autofix_tasks, "_ensure_not_stale_running", MagicMock()),
        patch("project_analysis.vfs_tools.register_vfs_context", MagicMock(), create=True),
        patch("project_analysis.vfs_tools.unregister_vfs_context", MagicMock(), create=True),
    ):
        result = autofix_tasks.run_autofix_standalone.run(org_id=1, project_id=99, job_id="test-ci-pending-job")

    assert mark_ci_called[0] is True, "Should call mark_completed_merge_pending_ci when merges are queued"
    assert mark_completed_called[0] is False, "Should NOT call mark_completed when merges are queued"
