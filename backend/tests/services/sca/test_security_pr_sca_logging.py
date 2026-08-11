"""Security: PR SCA runner must not emit tracebacks or exception text into logs."""

from __future__ import annotations

import logging
from unittest.mock import MagicMock, patch

import pytest

import tasks.pr_analysis_tasks as mod
from services.sca.models import DependencyRequest


def test_run_sca_failure_logs_warning_without_traceback(caplog: pytest.LogCaptureFixture) -> None:
    extracted = MagicMock()
    extracted.had_supported_dependency_file = True
    extracted.packages = [
        DependencyRequest(ecosystem="npm", name="lodash", requested_specifier="^4.0.0"),
    ]
    extracted.changed_files = ["package.json"]
    extracted.lockfile_only = False
    extracted.parser_warnings = []

    pr_diff = """diff --git a/package.json b/package.json
--- a/package.json
+++ b/package.json
@@ -1 +1 @@
-{}
+{"dependencies":{"lodash":"^4.0.0"}}
"""

    with caplog.at_level(logging.WARNING, logger="tasks.pr_analysis_tasks"):
        with patch.object(mod, "_load_dependency_baseline_snapshot", return_value=None):
            with patch("services.sca.pr_extractors.extract_dependency_changes", return_value=extracted):
                with patch(
                    "services.sca.engine.verify_dependencies", side_effect=RuntimeError("Bearer ghp_super_secret")
                ):
                    out = mod.run_sca_for_pr_if_dependency_files_changed(
                        org_id=1,
                        project_id=1,
                        repo_full_name="o/r",
                        pr_number=42,
                        pr_url="https://example/pr/42",
                        pr_diff=pr_diff,
                        head_sha="abc123",
                    )

    assert out.get("ok") is False
    assert "Traceback" not in caplog.text
    assert "Bearer" not in caplog.text
    assert "ghp_super_secret" not in caplog.text
    assert "sca.pr_runner_failed" in caplog.text
