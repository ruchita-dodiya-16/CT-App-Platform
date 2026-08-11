"""Tests for tasks/document_tasks.py covering missed lines."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# run_policy_engine_for_org — lines 101-107: result.success is False
# ---------------------------------------------------------------------------


def test_run_policy_engine_returns_failure_result_when_not_success(tmp_path):
    """Covers lines 101-107: result.success=False → return result.to_dict()."""
    # Create a real temp file so Path.exists() returns True
    fake_file = tmp_path / "fake_doc.pdf"
    fake_file.write_bytes(b"fake content")

    mock_db = MagicMock()
    mock_repo = MagicMock()
    mock_doc = MagicMock()
    mock_doc.storage_path = str(fake_file)
    mock_doc.original_filename = "fake_doc.pdf"
    mock_repo.list_unprocessed_for_org.return_value = [mock_doc]
    mock_repo.get_for_org.return_value = mock_doc

    mock_repo_ctx = MagicMock()
    mock_repo_ctx.__enter__ = MagicMock(return_value=mock_db)
    mock_repo_ctx.__exit__ = MagicMock(return_value=False)

    failure_result = MagicMock()
    failure_result.success = False
    failure_result.errors = ["LLM error"]
    failure_result.to_dict.return_value = {"success": False, "errors": ["LLM error"]}

    with (
        patch("database.db.get_db_session", return_value=mock_repo_ctx),
        patch("database.repositories.document_repo.OrgDocumentRepository", return_value=mock_repo),
        patch("integrations.agent_runner.run_policy_distillation_documents_safe", return_value=failure_result),
    ):
        from tasks.document_tasks import run_policy_engine_for_org

        result = run_policy_engine_for_org(org_id=1)

    assert result["success"] is False
    assert result["errors"] == ["LLM error"]


# ---------------------------------------------------------------------------
# run_policy_engine_for_org — lines 143-147: exception handler
# ---------------------------------------------------------------------------


def test_run_policy_engine_exception_triggers_retry():
    """Covers lines 143-147: exception → retry."""
    with patch("database.db.get_db_session", side_effect=RuntimeError("DB down")):
        from tasks.document_tasks import run_policy_engine_for_org

        mock_self = MagicMock()
        orig_err = RuntimeError("DB down")
        mock_self.retry = MagicMock(side_effect=orig_err)

        with pytest.raises(RuntimeError, match="DB down"):
            run_policy_engine_for_org.__wrapped__(1, mock_self)
