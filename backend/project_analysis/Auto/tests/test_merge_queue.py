"""Unit tests for the deferred merge queue: enqueue, retry, webhook dispatch, engine integration."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Merge queue service helpers
# ---------------------------------------------------------------------------


class TestMergeQueueService:
    """Tests for services.autofix_merge_queue_service helper functions."""

    @patch("services.autofix_merge_queue_service.get_db_session")
    def test_enqueue_creates_row(self, mock_session):
        from services.autofix_merge_queue_service import enqueue

        mock_db = MagicMock()
        mock_session.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session.return_value.__exit__ = MagicMock(return_value=False)
        mock_db.query.return_value.filter.return_value.first.return_value = None

        class _FakeRow:
            id = 42

        mock_db.add = MagicMock()
        mock_db.flush = MagicMock()

        with patch(
            "services.autofix_merge_queue_service.AutoFixMergeQueue",
            return_value=_FakeRow(),
        ):
            row_id = enqueue(
                project_id=1,
                run_id="run-abc",
                repo_full_name="acme/app",
                pr_number=10,
                finding_id="F-001",
                last_error="Branch protection",
            )
            assert row_id == 42

    @patch("services.autofix_merge_queue_service.get_db_session")
    def test_expire_stale_marks_expired(self, mock_session):
        from services.autofix_merge_queue_service import expire_stale

        expired_row = MagicMock()
        expired_row.status = "pending"
        expired_row.expires_at = datetime.now(timezone.utc) - timedelta(hours=1)

        mock_db = MagicMock()
        mock_session.return_value.__enter__ = MagicMock(return_value=mock_db)
        mock_session.return_value.__exit__ = MagicMock(return_value=False)
        mock_db.query.return_value.filter.return_value.all.return_value = [expired_row]

        count = expire_stale()
        assert count == 1
        assert expired_row.status == "expired"


# ---------------------------------------------------------------------------
# Engine _attempt_auto_merge enqueue-on-block
# ---------------------------------------------------------------------------


class TestEngineEnqueueOnBlock:
    """Verify that _attempt_auto_merge enqueues when merge is blocked."""

    def _make_engine(self, merge_result: dict[str, Any]) -> Any:
        from project_analysis.Auto.engine import AutoFixEngine

        mock_client = MagicMock()
        mock_client.merge_pr.return_value = merge_result
        mock_client.owner = "acme"
        mock_client.repo = "app"

        engine = AutoFixEngine(
            project_id=1,
            github_client=mock_client,
            auto_merge=True,
            run_id="run-123",
            enable_ai_reasoner=False,
        )
        return engine

    @patch("services.autofix_merge_queue_service.enqueue", return_value=99)
    def test_merge_blocked_enqueues(self, mock_enqueue):
        engine = self._make_engine(
            {
                "merge_status": "failed",
                "merged": False,
                "merge_error": "Branch protection blocks merge",
                "http_status": 405,
            }
        )

        result = engine._attempt_auto_merge(10, finding_id="F-001")
        assert result["merge_status"] == "queued"
        mock_enqueue.assert_called_once()
        call_kwargs = mock_enqueue.call_args[1]
        assert call_kwargs["pr_number"] == 10
        assert call_kwargs["repo_full_name"] == "acme/app"
        assert call_kwargs["run_id"] == "run-123"

    def test_merge_success_no_enqueue(self):
        engine = self._make_engine(
            {
                "merge_status": "merged",
                "merged": True,
                "merge_sha": "abc123",
            }
        )

        with patch("services.autofix_merge_queue_service.enqueue") as mock_enqueue:
            result = engine._attempt_auto_merge(10, finding_id="F-001")
            assert result["merged"] is True
            mock_enqueue.assert_not_called()

    @patch("services.autofix_merge_queue_service.enqueue", return_value=99)
    def test_409_conflict_enqueues(self, mock_enqueue):
        engine = self._make_engine(
            {
                "merge_status": "failed",
                "merged": False,
                "merge_error": "Required review missing",
                "http_status": 409,
            }
        )

        result = engine._attempt_auto_merge(10, finding_id="F-002")
        assert result["merge_status"] == "queued"
        mock_enqueue.assert_called_once()


# ---------------------------------------------------------------------------
# Webhook dispatch to retry_queued_merge
# ---------------------------------------------------------------------------


class TestWebhookMergeRetry:
    """Verify that CI and review webhook events trigger merge retries."""

    @patch("tasks.webhook_tasks._mark_processed")
    @patch("tasks.webhook_tasks._maybe_retry_queued_merge")
    @patch("tasks.webhook_tasks.get_db_session")
    def test_ci_event_calls_maybe_retry(self, mock_db, mock_retry, mock_mark):
        from tasks.webhook_tasks import process_webhook_event

        process_webhook_event.apply(
            args=[
                1,
                {
                    "category": "ci",
                    "event_type": "ci.completed",
                    "metadata": {
                        "repo_full_name": "acme/app",
                        "conclusion": "success",
                    },
                },
            ]
        )

        mock_retry.assert_called_once()
        call_args = mock_retry.call_args[0]
        assert call_args[0] == 1  # event_id

    @patch("tasks.webhook_tasks._mark_processed")
    @patch("tasks.webhook_tasks._maybe_retry_queued_merge")
    @patch("tasks.webhook_tasks._handle_pull_request_event")
    @patch("tasks.webhook_tasks.get_db_session")
    def test_approved_review_calls_maybe_retry(self, mock_db, mock_pr, mock_retry, mock_mark):
        from tasks.webhook_tasks import process_webhook_event

        process_webhook_event.apply(
            args=[
                2,
                {
                    "category": "pull_request",
                    "event_type": "pull_request.submitted",
                    "metadata": {
                        "repo_full_name": "acme/app",
                        "pr_number": 10,
                        "review_state": "approved",
                    },
                },
            ]
        )

        mock_retry.assert_called_once()

    @patch("tasks.webhook_tasks._mark_processed")
    @patch("tasks.webhook_tasks._maybe_retry_queued_merge")
    @patch("tasks.webhook_tasks._handle_pull_request_event")
    @patch("tasks.webhook_tasks.get_db_session")
    def test_non_approved_review_does_not_retry(self, mock_db, mock_pr, mock_retry, mock_mark):
        from tasks.webhook_tasks import process_webhook_event

        process_webhook_event.apply(
            args=[
                3,
                {
                    "category": "pull_request",
                    "event_type": "pull_request.submitted",
                    "metadata": {
                        "repo_full_name": "acme/app",
                        "pr_number": 10,
                        "review_state": "commented",
                    },
                },
            ]
        )

        mock_retry.assert_not_called()


# ---------------------------------------------------------------------------
# GitHub plugin: check_suite PR number extraction
# ---------------------------------------------------------------------------


class TestCheckSuitePRExtraction:
    """Verify that check_suite events extract PR numbers into metadata."""

    @pytest.mark.asyncio
    async def test_check_suite_extracts_pr_number(self):
        from plugins.version_control.github.plugin import GitHubPlugin

        plugin = GitHubPlugin.__new__(GitHubPlugin)
        plugin.plugin_id = "github"
        plugin._bot_install_installations = {}

        payload = {
            "action": "completed",
            "check_suite": {
                "name": "CI",
                "conclusion": "success",
                "status": "completed",
                "pull_requests": [{"number": 42}, {"number": 43}],
            },
            "repository": {"full_name": "acme/app"},
            "sender": {"login": "bot"},
            "organization": {},
            "installation": {"id": 123},
        }
        headers = {
            "x-github-event": "check_suite",
            "x-github-delivery": "delivery-abc",
        }

        result = await plugin.handle_webhook(org_id=1, payload=payload, headers=headers)

        metadata = result.get("metadata", {})
        assert metadata.get("pr_number") == 42
        assert metadata.get("pr_numbers") == [42, 43]
