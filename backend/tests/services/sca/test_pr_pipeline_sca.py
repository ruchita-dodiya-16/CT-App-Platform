"""SCA-specific PR pipeline tests (TC-PR-01..06, TC-PR-09, TC-PR-10).

These exercise ``run_sca_for_pr_if_dependency_files_changed`` in isolation,
using the same Celery-stubbed ``_load_mod`` pattern as
``backend/tests/test_pr_analysis_tasks.py``. The full pipeline integration is
intentionally NOT exercised here; the SCA-specific contract surface is the
runner function and the inner pipeline-hook orchestration owned by SCA.
"""

from __future__ import annotations

import importlib
import logging
from unittest.mock import MagicMock, patch


def _load_mod():
    """Import pr_analysis_tasks with Celery + ChainableTask stubbed out."""
    fake_celery = MagicMock()
    fake_celery.task = lambda **kw: lambda fn: fn
    fake_chainable = MagicMock()
    with patch.dict(
        "sys.modules",
        {
            "celery_app": MagicMock(celery=fake_celery),
            "tasks.chainable_task": MagicMock(ChainableTask=fake_chainable),
        },
    ):
        import tasks.pr_analysis_tasks as mod

        importlib.reload(mod)
        return mod


def _make_diff(path: str, added: list[str]) -> str:
    body = "\n".join(f"+{line}" for line in added)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,0 +1,{len(added)} @@\n{body}\n"


def _build_block_result(*, source_file: str, severity: str = "critical"):
    from services.sca.models import (
        PackageFinding,
        ResultMetadata,
        VerifyDependenciesResult,
    )

    res = VerifyDependenciesResult(
        verdict="block",
        summary="lodash is vulnerable",
        blocked_packages=[
            PackageFinding(
                ecosystem="npm",
                name="lodash",
                resolved_version="4.17.21",
                severity=severity,
                reason_codes=["known_vulnerability"],
                reason="vuln",
                source_file=source_file,
            )
        ],
        risky_packages=[],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026-01-01T00:00:00Z", data_sources=["osv"]),
    )
    res._source_failures = []
    return res


def _build_warn_result(*, source_file: str):
    from services.sca.models import (
        PackageFinding,
        ResultMetadata,
        VerifyDependenciesResult,
    )

    res = VerifyDependenciesResult(
        verdict="warn",
        summary="lodash has trust signals",
        blocked_packages=[],
        risky_packages=[
            PackageFinding(
                ecosystem="npm",
                name="lodash",
                severity="medium",
                reason_codes=["new_package"],
                reason="newly published",
                source_file=source_file,
            )
        ],
        safer_versions=[],
        safer_alternatives=[],
        reasons=[],
        metadata=ResultMetadata(checked_at="2026-01-01T00:00:00Z", data_sources=["npm_registry"]),
    )
    res._source_failures = []
    return res


def test_pr_diff_with_dependency_file_triggers_engine_call():
    """TC-PR-01: SCA runner invokes verify_dependencies when diff touches a dep file."""
    mod = _load_mod()
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    with patch("services.sca.engine.verify_dependencies") as mock_engine:
        mock_engine.return_value = _build_block_result(source_file="package.json")
        with patch.object(mod, "_post_pr_review"):
            with patch.object(mod, "_post_pr_issue_comment"):
                with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
                    with patch.object(mod, "get_redis"):
                        mod.run_sca_for_pr_if_dependency_files_changed(
                            org_id=1,
                            project_id=1,
                            repo_full_name="o/r",
                            pr_number=1,
                            pr_url="http",
                            pr_diff=diff,
                            head_sha="abc",
                        )
    assert mock_engine.called, "verify_dependencies must be invoked when PR touches a dep file"


def test_pr_diff_without_dependency_file_skips_engine_call():
    """TC-PR-02: SCA runner returns no_dependency_changes when no dep files changed."""
    mod = _load_mod()
    res = mod.run_sca_for_pr_if_dependency_files_changed(
        org_id=1,
        project_id=1,
        repo_full_name="o/r",
        pr_number=1,
        pr_url="http",
        pr_diff=_make_diff("main.py", ["x = 1"]),
        head_sha="abc",
    )
    assert res["ran"] is False, "SCA must not run when diff has no allowlisted dependency file"
    assert res["reason"] == "no_dependency_changes"


def test_block_inline_comments_posted_when_line_mappable():
    """TC-PR-03: block finding routed via _post_pr_review."""
    mod = _load_mod()
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    with patch("services.sca.engine.verify_dependencies", return_value=_build_block_result(source_file="package.json")):
        with patch.object(mod, "_post_pr_review") as mock_review:
            with patch.object(mod, "_post_pr_issue_comment"):
                with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
                    with patch.object(mod, "get_redis"):
                        mod.run_sca_for_pr_if_dependency_files_changed(
                            org_id=1,
                            project_id=1,
                            repo_full_name="o/r",
                            pr_number=1,
                            pr_url="http",
                            pr_diff=diff,
                            head_sha="abc",
                        )
    assert mock_review.called, "inline comments must be posted via _post_pr_review when finding maps to diff"


def test_lockfile_only_block_falls_back_to_summary():
    """TC-PR-04: lockfile-only block routes to summary, not inline."""
    mod = _load_mod()
    diff = _make_diff("package-lock.json", ['"lodash": {"version": "4.17.20"}'])
    with patch(
        "services.sca.engine.verify_dependencies", return_value=_build_block_result(source_file="package-lock.json")
    ):
        with patch.object(mod, "_post_pr_review") as mock_review:
            with patch.object(mod, "_post_pr_issue_comment") as mock_summary:
                with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
                    with patch.object(mod, "get_redis"):
                        mod.run_sca_for_pr_if_dependency_files_changed(
                            org_id=1,
                            project_id=1,
                            repo_full_name="o/r",
                            pr_number=1,
                            pr_url="http",
                            pr_diff=diff,
                            head_sha="abc",
                        )
    assert not mock_review.called, "lockfile-only findings must not produce inline comments"
    assert mock_summary.called, "lockfile-only block must produce a summary comment"


def test_one_summary_comment_for_warn():
    """TC-PR-05: warn always emits a summary."""
    mod = _load_mod()
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    with patch("services.sca.engine.verify_dependencies", return_value=_build_warn_result(source_file="package.json")):
        with patch.object(mod, "_post_pr_review"):
            with patch.object(mod, "_post_pr_issue_comment") as mock_summary:
                with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
                    with patch.object(mod, "get_redis"):
                        mod.run_sca_for_pr_if_dependency_files_changed(
                            org_id=1,
                            project_id=1,
                            repo_full_name="o/r",
                            pr_number=1,
                            pr_url="http",
                            pr_diff=diff,
                            head_sha="abc",
                        )
    summary_calls = [c for c in mock_summary.call_args_list if "orphaned" not in str(c.args)]
    assert summary_calls, "warn verdict must produce at least one summary comment"


def test_pr_runner_returns_persistable_sca_payload_and_unified_findings():
    mod = _load_mod()
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    baseline_payload = {
        "context": {"project_id": 1, "source": "baseline", "run_id": 9},
        "result": _build_block_result(source_file="package.json").model_dump(mode="json"),
    }
    with patch("services.sca.engine.verify_dependencies", return_value=_build_block_result(source_file="package.json")):
        with patch.object(mod, "_post_pr_review"):
            with patch.object(mod, "_post_pr_issue_comment"):
                with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
                    with patch.object(mod, "get_redis"):
                        out = mod.run_sca_for_pr_if_dependency_files_changed(
                            org_id=1,
                            project_id=1,
                            repo_full_name="o/r",
                            pr_number=1,
                            pr_url="http",
                            pr_diff=diff,
                            head_sha="abc",
                            baseline_sca_payload=baseline_payload,
                        )
    assert out["sca_payload"]["context"]["project_id"] == 1
    assert out["sca_payload"]["context"]["pr_number"] == 1
    assert out["sca_findings"][0]["type"] == "SCA"
    assert out["sca_findings"][0]["pr_status"] == "modified"


def test_v3_pr_mode_fetches_head_files_and_passes_source_context():
    """V3 PR path must pass real source_files into the deterministic engine."""
    mod = _load_mod()
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    head_files = {
        "package.json": '{"dependencies": {"lodash": "^4.17.21"}}',
        "src/app.js": "import lodash from 'lodash';\nlodash.flatten([]);\n",
    }
    with patch.dict(
        "os.environ",
        {
            "MCP_SECURITY_SCA_TRANSITIVE_ENABLED": "true",
            "MCP_SECURITY_SCA_REACHABILITY_ENABLED": "true",
        },
        clear=False,
    ):
        with patch.object(mod, "_fetch_sca_head_files_for_pr", return_value=head_files) as mock_fetch:
            with patch("services.sca.engine.verify_dependencies") as mock_engine:
                mock_engine.return_value = _build_block_result(source_file="package.json")
                with patch.object(mod, "_post_pr_review"):
                    with patch.object(mod, "_post_pr_issue_comment"):
                        with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
                            with patch.object(mod, "get_redis"):
                                mod.run_sca_for_pr_if_dependency_files_changed(
                                    org_id=1,
                                    project_id=1,
                                    repo_full_name="o/r",
                                    pr_number=1,
                                    pr_url="http",
                                    pr_diff=diff,
                                    head_sha="abc",
                                )
    assert mock_fetch.called, "v3 PR mode must fetch bounded head file contents"
    kwargs = mock_engine.call_args.kwargs
    assert kwargs["source_files"] == head_files


def test_pr_notification_logs_record_required_fields(caplog):
    """TC-PR-09: sca.pr_notify log emits required fields even on no-op early return."""
    mod = _load_mod()
    with caplog.at_level(logging.INFO, logger="tasks.pr_analysis_tasks"):
        mod.run_sca_for_pr_if_dependency_files_changed(
            org_id=1,
            project_id=1,
            repo_full_name="o/r",
            pr_number=1,
            pr_url="http",
            pr_diff=_make_diff("main.py", ["x = 1"]),
            head_sha="abc",
        )
    assert "sca.pr_notify" in caplog.text, "PR notify log line must be emitted"
    assert "inline_count=" in caplog.text
    assert "summary_sent=" in caplog.text
    assert "slack_sent=" in caplog.text
    assert "dedupe_key=" in caplog.text


def test_sca_runner_swallows_internal_exception_returning_dict():
    """TC-PR-10: SCA runner contract — internal exception returns {'ok': False, ...}, never raises."""
    mod = _load_mod()
    diff = _make_diff("package.json", ['    "lodash": "^4.17.21",'])
    with patch("services.sca.engine.verify_dependencies", side_effect=RuntimeError("engine boom")):
        with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
            with patch.object(mod, "get_redis"):
                out = mod.run_sca_for_pr_if_dependency_files_changed(
                    org_id=1,
                    project_id=1,
                    repo_full_name="o/r",
                    pr_number=1,
                    pr_url="http",
                    pr_diff=diff,
                    head_sha="abc",
                )
    assert out["ok"] is False, "internal SCA failure must produce ok=False"
    assert out["ran"] is True, "internal SCA failure must report ran=True"
    assert "error" in out, "internal SCA failure must include error field"
