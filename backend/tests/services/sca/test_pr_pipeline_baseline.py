"""Baseline `dependencies.json` artifact write tests (TC-PR-11, TC-PR-12, TC-HP-04, TC-FAIL-04)."""

from __future__ import annotations

import importlib
from unittest.mock import MagicMock, patch


def _load_mod():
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


def test_baseline_dependencies_json_writes_when_files_present(tmp_path):
    """TC-PR-11 / TC-HP-04: baseline writer creates dependencies.json with parsed entries."""
    mod = _load_mod()
    pkg_path = tmp_path / "package.json"
    pkg_path.write_text('{"dependencies": {"lodash": "^4.17.21"}}', encoding="utf-8")
    cloned_repos = [{"workspace": str(tmp_path), "repo_full_name": "o/r"}]

    with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
        with patch.object(mod, "_dependency_manifest_files", return_value={"package.json": pkg_path}):
            mock_write = MagicMock()
            with patch.dict(
                "sys.modules",
                {"services.mcp_security._io": MagicMock(atomic_write_text=mock_write)},
            ):
                mod._write_dependencies_baseline_artifact(project_id=1, org_id=1, cloned_repos=cloned_repos)

    assert mock_write.called, "atomic_write_text must be called for dependencies.json"
    target_path = mock_write.call_args.args[0]
    assert "dependencies.json" in str(target_path), "write target must be dependencies.json"


def test_baseline_dependencies_json_write_failure_does_not_fail_baseline(tmp_path):
    """TC-PR-12 / TC-FAIL-04: artifact write failure must be swallowed (no exception)."""
    mod = _load_mod()
    pkg_path = tmp_path / "package.json"
    pkg_path.write_text('{"dependencies": {"lodash": "^4.17.21"}}', encoding="utf-8")
    cloned_repos = [{"workspace": str(tmp_path), "repo_full_name": "o/r"}]

    def _explode(*args, **kwargs):
        raise OSError("disk full")

    with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
        with patch.object(mod, "_dependency_manifest_files", return_value={"package.json": pkg_path}):
            with patch.dict(
                "sys.modules",
                {"services.mcp_security._io": MagicMock(atomic_write_text=_explode)},
            ):
                mod._write_dependencies_baseline_artifact(project_id=1, org_id=1, cloned_repos=cloned_repos)
