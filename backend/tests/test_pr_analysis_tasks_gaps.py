"""Additional tests to cover remaining gaps in tasks/pr_analysis_tasks.py.

Targets specific uncovered lines identified from coverage report:
- Lines 358-360: OSError reading branch_info.txt in _read_workspace_branch
- Lines 420-424: _maybe_create_baseline happy path (returns baseline_id)
- Lines 448-449: Exception reading architecture.mmd in _load_baseline_artifacts
- Lines 460-461: Exception reading JSON files in _load_baseline_artifacts
- Line 619: continue in _filter_comments_to_diff when path/line invalid
- Lines 712-742: _post async function inside _post_pr_issue_comment
- Lines 870-871: exception handler in _post_pr_review_comment
- Line 1122: early return when repo is None in _resolve_baseline_context
- Lines 1309-1310, 1321-1322: exception handlers in _run_baseline_analysis_impl
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# _read_workspace_branch — line 358-360: OSError on read_text
# ---------------------------------------------------------------------------


def test_read_workspace_branch_oserror_returns_empty(tmp_path):
    from tasks.pr_analysis_tasks import _read_workspace_branch

    with patch("project_analysis.workspace.repos_root", return_value=tmp_path):
        # Create the directory structure and file so is_file() returns True
        repo_dir = tmp_path / "owner__myrepo"
        repo_dir.mkdir(parents=True)
        branch_file = repo_dir / "branch_info.txt"
        branch_file.write_text("branch: main\n")

        # Now mock read_text to raise OSError to cover lines 358-360
        from pathlib import Path

        with patch.object(Path, "read_text", side_effect=OSError("permission denied")):
            result = _read_workspace_branch(project_id=1, repo_full_name="owner/myrepo", org_id=1)
        assert result == ""


# ---------------------------------------------------------------------------
# _load_baseline_artifacts — lines 448-449: Exception reading mmd
# ---------------------------------------------------------------------------


def test_load_baseline_artifacts_mmd_read_exception(tmp_path):
    from tasks.pr_analysis_tasks import _load_baseline_artifacts

    with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
        # Create a directory at the .mmd path to trigger IsADirectoryError
        mmd_path = tmp_path / "architecture.mmd"
        mmd_path.mkdir()  # directory, not file — but is_file() returns False for dirs
        # Instead, create the file, then make reading fail via mock
        mmd_path.rmdir()
        mmd_path.write_text("content")
        # Mock read_text to raise
        with patch.object(Path, "read_text", side_effect=OSError("read error")):
            result = _load_baseline_artifacts(project_id=1, org_id=1)
        assert result["architecture_mermaid"] == ""


# ---------------------------------------------------------------------------
# _load_baseline_artifacts — lines 460-461: Exception reading JSON
# ---------------------------------------------------------------------------


def test_load_baseline_artifacts_json_read_exception(tmp_path):
    from tasks.pr_analysis_tasks import _load_baseline_artifacts

    with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
        # Create a malformed JSON file to trigger json.load error
        json_path = tmp_path / "threat_model.json"
        json_path.write_text("{invalid json}")

        result = _load_baseline_artifacts(project_id=1, org_id=1)
        assert result["threat_model"] == {}


# ---------------------------------------------------------------------------
# _maybe_create_baseline — lines 420-424: calls ThreatModelService
# ---------------------------------------------------------------------------


def test_create_baseline_from_disk_creates_when_threat_model_present(tmp_path):
    from tasks.pr_analysis_tasks import _create_baseline_from_disk

    artifacts = {
        "architecture_mermaid": "graph LR",
        "threat_model": {},
        "validated_threat_model": {"findings": [{"id": "T1"}]},
    }

    with (
        patch("tasks.pr_analysis_tasks._workspace_matches_branch", return_value=True),
        patch("tasks.pr_analysis_tasks._load_baseline_artifacts", return_value=artifacts),
        patch("tasks.pr_analysis_tasks.ThreatModelService") as mock_tms,
    ):
        mock_tms.create_initial_baseline.return_value = 42

        result = _create_baseline_from_disk(
            project_id=1,
            repo_full_name="owner/repo",
            base_branch="main",
            org_id=1,
        )

        assert result == 42
        mock_tms.create_initial_baseline.assert_called_once()


def test_create_baseline_from_disk_returns_none_when_no_threat_model(tmp_path):
    from tasks.pr_analysis_tasks import _create_baseline_from_disk

    artifacts = {
        "architecture_mermaid": "",
        "threat_model": {},
        "validated_threat_model": {},
    }

    with (
        patch("tasks.pr_analysis_tasks._workspace_matches_branch", return_value=True),
        patch("tasks.pr_analysis_tasks._load_baseline_artifacts", return_value=artifacts),
    ):
        result = _create_baseline_from_disk(
            project_id=1,
            repo_full_name="owner/repo",
            base_branch="main",
            org_id=1,
        )
        assert result is None


# ---------------------------------------------------------------------------
# _filter_comments_to_diff — line 619: continue when path/line invalid
# ---------------------------------------------------------------------------


def test_filter_comments_to_diff_skips_invalid_path_and_line():
    """Covers line 619: continue when path is empty or line is not an int."""
    from tasks.pr_analysis_tasks import _filter_comments_to_diff

    # Use a diff that DOES produce commentable lines so line_map is non-empty
    diff = (
        "diff --git a/file.py b/file.py\n"
        "index abc..def 100644\n"
        "--- a/file.py\n"
        "+++ b/file.py\n"
        "@@ -1,3 +1,4 @@\n"
        " context\n"
        "-old line\n"
        "+new line1\n"
        "+new line2\n"
        " context\n"
    )
    comments = [
        {"path": "", "line": 2, "body": "no path"},  # empty path → skip (line 619)
        {"path": "file.py", "line": None, "body": "no line"},  # None line → skip (line 619)
        {"path": "file.py", "line": "str", "body": "str line"},  # non-int → skip (line 619)
    ]
    inline, orphaned = _filter_comments_to_diff(
        comments=comments,
        pr_diff=diff,
        repo_full_name="owner/repo",
        pr_number=1,
    )
    # All 3 comments have invalid path or non-int line → all skipped
    assert inline == []
    assert orphaned == []


# ---------------------------------------------------------------------------
# _post_pr_issue_comment — lines 712-742: the async _post function
# ---------------------------------------------------------------------------


def test_post_pr_issue_comment_success():
    """Covers lines 712-742: async _post function with successful response."""
    import asyncio

    from tasks.pr_analysis_tasks import _post_pr_issue_comment

    mock_response = MagicMock()
    mock_response.status_code = 201
    mock_response.text = ""

    async def fake_post(*args, **kwargs):
        return mock_response

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = fake_post

    real_loop = asyncio.new_event_loop()
    try:
        with (
            patch("tasks.pr_analysis_tasks._get_or_create_event_loop", return_value=real_loop),
            patch("services.vcs_integration_service.VCSIntegrationService.get_valid_token", return_value="token123"),
            patch("httpx.AsyncClient", return_value=mock_client),
        ):
            _post_pr_issue_comment(
                org_id=1,
                repo_full_name="owner/repo",
                pr_number=42,
                body="test comment",
                label="test",
            )
    finally:
        real_loop.close()


def test_post_pr_issue_comment_failure_response():
    """Covers lines 730-737: warning log for non-200 response."""
    import asyncio

    from tasks.pr_analysis_tasks import _post_pr_issue_comment

    mock_response = MagicMock()
    mock_response.status_code = 422
    mock_response.text = "Unprocessable Entity"

    async def fake_post(*args, **kwargs):
        return mock_response

    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = fake_post

    real_loop = asyncio.new_event_loop()
    try:
        with (
            patch("tasks.pr_analysis_tasks._get_or_create_event_loop", return_value=real_loop),
            patch("services.vcs_integration_service.VCSIntegrationService.get_valid_token", return_value="token123"),
            patch("httpx.AsyncClient", return_value=mock_client),
        ):
            _post_pr_issue_comment(
                org_id=1,
                repo_full_name="owner/repo",
                pr_number=42,
                body="test comment",
                label="test",
            )
    finally:
        real_loop.close()


def test_emit_pr_analysis_brain_atoms_includes_change_id_and_threats():
    from tasks.pr_analysis_tasks import _emit_pr_analysis_brain_atoms

    pr_result = {
        "metadata": {
            "repositories": [{"name": "owner/repo", "commit": "abc123"}],
            "total_findings": 1,
        },
        "findings": [
            {
                "title": "Unsanitized input reaches SQL query",
                "threat_description": "User input flows into query construction.",
                "severity": "high",
                "confidence": 0.9,
                "locations": [
                    {"repo": "owner/repo", "file": "app/db.py", "lines": "12-19", "role": "sink"}
                ],
                "evidence": "String concatenation builds the query.",
                "impact": "SQL injection",
                "fix": "Use parameterized queries",
            }
        ],
    }

    with patch("services.brain_bridge.fork_emit_pa_atoms") as mock_emit:
        _emit_pr_analysis_brain_atoms(
            org_id=1,
            project_id=2,
            repo_full_name="owner/repo",
            pr_number=7,
            base_branch="main",
            head_sha="29d5d762d19eccd671851fbe52fe76540e590511",
            pr_result=pr_result,
        )

    mock_emit.assert_called_once()
    payload = mock_emit.call_args.args[0]
    assert payload["change_id"].startswith("chg_pr_")
    assert payload["pr_number"] == 7
    assert payload["services"][0]["repo"] == "owner/repo"
    assert payload["threats"][0]["severity"] == "high"
    assert payload["threats"][0]["path"] == "app/db.py"


def test_emit_pr_analysis_governance_verdict_maps_approve_to_pass():
    from tasks.pr_analysis_tasks import _emit_pr_analysis_governance_verdict

    phase3_data = {
        "recommendation": {
            "action": "approve",
            "summary": "No drift detected. PR can proceed.",
            "reasons": ["No security-relevant changes detected"],
            "confidence": 1.0,
        }
    }

    with patch("services.brain_bridge.fork_emit_governance_verdict") as mock_emit:
        _emit_pr_analysis_governance_verdict(
            org_id=1,
            repo_full_name="owner/repo",
            pr_number=7,
            base_branch="main",
            head_sha="29d5d762d19eccd671851fbe52fe76540e590511",
            phase3_data=phase3_data,
        )

    mock_emit.assert_called_once()
    payload = mock_emit.call_args.args[0]
    assert payload["change_id"].startswith("chg_pr_")
    assert payload["verdict"] == "pass"
    assert payload["severity"] == "low"
    assert payload["policy_id"] == "pr_phase3_recommendation"


def test_post_pr_issue_comment_no_token_skips():
    """When no VCS token is available, the function should return early."""
    import asyncio

    from tasks.pr_analysis_tasks import _post_pr_issue_comment

    real_loop = asyncio.new_event_loop()
    try:
        with (
            patch("tasks.pr_analysis_tasks._get_or_create_event_loop", return_value=real_loop),
            patch("services.vcs_integration_service.VCSIntegrationService.get_valid_token", return_value=None),
        ):
            _post_pr_issue_comment(
                org_id=1,
                repo_full_name="owner/repo",
                pr_number=42,
                body="test comment",
                label="test",
            )
    finally:
        real_loop.close()


def test_post_pr_issue_comment_exception_swallowed():
    """Exception in _post_pr_issue_comment should be logged, not raised."""
    from tasks.pr_analysis_tasks import _post_pr_issue_comment

    with patch("tasks.pr_analysis_tasks._get_or_create_event_loop", side_effect=RuntimeError("loop error")):
        # Should not raise — exceptions are swallowed
        _post_pr_issue_comment(
            org_id=1,
            repo_full_name="owner/repo",
            pr_number=42,
            body="test comment",
            label="test",
        )


# ---------------------------------------------------------------------------
# _resolve_baseline_context — line 1122: returns early when repo is None
# ---------------------------------------------------------------------------


def test_resolve_baseline_context_returns_when_no_repo():
    """When the DB query finds no repo, returns the original (empty) values unchanged."""
    from tasks.pr_analysis_tasks import _resolve_baseline_context

    mock_session = MagicMock()
    mock_query = MagicMock()
    # Production chain: session.query(OrgRepository).join(...).filter(...).order_by(...)
    mock_query.join.return_value = mock_query
    mock_query.filter.return_value = mock_query
    mock_query.order_by.return_value = mock_query
    mock_query.first.return_value = None  # no repo found
    mock_session.query.return_value = mock_query

    mock_ctx = MagicMock()
    mock_ctx.__enter__ = MagicMock(return_value=mock_session)
    mock_ctx.__exit__ = MagicMock(return_value=False)

    with patch("tasks.pr_analysis_tasks.get_db_session", return_value=mock_ctx):
        resolved_repo, resolved_branch = _resolve_baseline_context(
            project_id=1,
            repo_full_name="",
            base_branch="",
        )
        assert resolved_repo == ""
        assert resolved_branch == ""


# ---------------------------------------------------------------------------
# _post_pr_review — lines 870-871: exception handler
# ---------------------------------------------------------------------------


def test_post_pr_review_exception_swallowed():
    """Covers lines 870-871: exception in _post_pr_review is caught and logged."""
    from tasks.pr_analysis_tasks import _post_pr_review

    # Make the function raise during initial import/setup
    with patch("tasks.pr_analysis_tasks._filter_comments_to_diff", side_effect=RuntimeError("test error")):
        # Should not raise — the outer try/except swallows it
        _post_pr_review(
            org_id=1,
            repo_full_name="owner/repo",
            pr_number=42,
            review_payload={"body": "test", "verdict": "comment", "comments": []},
            pr_diff="",
        )
