"""Tests for _post_pr_review and _handle_phase3_outputs with review_payload.

Exercises the task-level integration: Phase 3 review_payload is dispatched
through the VCS facade, with fallback to the legacy PR comment path.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib
from unittest.mock import AsyncMock, MagicMock, patch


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


_SAMPLE_REVIEW_PAYLOAD = {
    "verdict": "comment",
    "summary": "Review recommended",
    "body": "## CognitivTrust Security Review\n\nFindings detected.",
    "comments": [
        {"path": "src/db.py", "line": 15, "body": "SQL Injection risk", "severity": "high"},
    ],
}


class TestPostPrReview:
    def test_posts_review_via_vcs_facade(self):
        mod = _load_mod()
        mock_result = {"ok": True, "review_id": 123, "state": "commented"}

        with patch(
            "services.vcs_integration_service.VCSIntegrationService.create_pr_review",
            new_callable=AsyncMock,
            return_value=mock_result,
        ) as mock_create:
            mod._post_pr_review(1, "org/repo", 42, _SAMPLE_REVIEW_PAYLOAD)

        mock_create.assert_called_once_with(
            org_id=1,
            owner="org",
            repo="repo",
            pr_number=42,
            body=_SAMPLE_REVIEW_PAYLOAD["body"],
            event="comment",
            comments=_SAMPLE_REVIEW_PAYLOAD["comments"],
        )

    def test_falls_back_to_pr_comment_on_failure(self):
        mod = _load_mod()
        fail_result = {"ok": False, "error": "token expired"}

        with patch(
            "services.vcs_integration_service.VCSIntegrationService.create_pr_review",
            new_callable=AsyncMock,
            return_value=fail_result,
        ):
            with patch.object(mod, "_post_pr_comment") as mock_comment:
                mod._post_pr_review(1, "org/repo", 42, _SAMPLE_REVIEW_PAYLOAD)

        mock_comment.assert_called_once()
        call_args = mock_comment.call_args
        assert call_args.args[0] == 1
        assert call_args.args[1] == "org/repo"
        assert call_args.args[2] == 42

    def test_skips_when_body_empty(self):
        mod = _load_mod()
        empty_payload = {"verdict": "comment", "summary": "", "body": "", "comments": []}

        with patch(
            "services.vcs_integration_service.VCSIntegrationService.create_pr_review",
            new_callable=AsyncMock,
        ) as mock_create:
            mod._post_pr_review(1, "org/repo", 42, empty_payload)

        mock_create.assert_not_called()

    def test_invalid_repo_name_skips(self):
        mod = _load_mod()

        with patch(
            "services.vcs_integration_service.VCSIntegrationService.create_pr_review",
            new_callable=AsyncMock,
        ) as mock_create:
            mod._post_pr_review(1, "noslash", 42, _SAMPLE_REVIEW_PAYLOAD)

        mock_create.assert_not_called()

    def test_filters_inline_comments_outside_diff(self):
        """Comments whose file is not in the diff are posted as a PR issue comment.
        Comments on a file that IS in the diff but on a non-hunk line are
        snapped to the nearest commentable line (not dropped).
        """
        mod = _load_mod()
        pr_diff = (
            "diff --git a/src/db.py b/src/db.py\n"
            "--- a/src/db.py\n"
            "+++ b/src/db.py\n"
            "@@ -10,3 +10,4 @@\n"
            " context\n"
            "+new_line_11\n"
            "+new_line_12\n"
            " context\n"
        )
        # Commentable lines in src/db.py: 10 (context), 11 (+), 12 (+), 13 (context)
        payload = {
            "verdict": "request_changes",
            "body": "## Review",
            "comments": [
                # Exactly on a diff line — kept as inline.
                {"path": "src/db.py", "line": 11, "body": "keep me inline"},
                # Outside the diff (line 500) — snapped to nearest hunk line (13).
                {"path": "src/db.py", "line": 500, "body": "snapped me"},
                # Path not in diff — goes to PR-level issue comment.
                {"path": "src/other.py", "line": 11, "body": "orphaned finding"},
            ],
        }
        review_captured = {}
        issue_comment_captured = []

        async def _fake_review(**kwargs):
            review_captured.update(kwargs)
            return {"ok": True, "review_id": 1}

        with (
            patch(
                "services.vcs_integration_service.VCSIntegrationService.create_pr_review",
                new=_fake_review,
            ),
            patch.object(mod, "_post_pr_issue_comment") as mock_issue_comment,
        ):
            mod._post_pr_review(1, "org/repo", 42, payload, pr_diff=pr_diff)
            issue_comment_captured = mock_issue_comment.call_args_list

        # Inline review: line 11 stays, line 500 snapped to 13
        assert review_captured["event"] == "request_changes"
        assert [c["line"] for c in review_captured["comments"]] == [11, 13]

        # Orphaned findings posted as PR issue comment
        assert len(issue_comment_captured) == 1
        call_kwargs = issue_comment_captured[0]
        orphaned_body = call_kwargs[0][3]  # positional: org_id, repo, pr, body
        assert "src/other.py" in orphaned_body
        assert "orphaned finding" in orphaned_body


class TestHandlePhase3OutputsWithReview:
    def test_uses_review_when_payload_present(self):
        mod = _load_mod()
        phase3_data = {
            "recommendation": {"action": "review"},
            "review_payload": _SAMPLE_REVIEW_PAYLOAD,
            "pr_comment": {"full_comment": "legacy comment"},
            "slack_alert": {"full_message": ""},
        }

        with patch.object(mod, "_post_pr_review") as mock_review:
            with patch.object(mod, "_post_pr_comment") as mock_comment:
                with patch.object(mod, "_send_chat_alert"):
                    mod._handle_phase3_outputs(1, "org/repo", 42, "http://pr", phase3_data)

        mock_review.assert_called_once()
        assert mock_review.call_args.args[:4] == (1, "org/repo", 42, _SAMPLE_REVIEW_PAYLOAD)
        mock_comment.assert_not_called()

    def test_falls_back_to_comment_when_no_review_payload(self):
        mod = _load_mod()
        phase3_data = {
            "recommendation": {"action": "approve"},
            "review_payload": {},
            "pr_comment": {"full_comment": "legacy comment"},
            "slack_alert": {"full_message": ""},
        }

        with patch.object(mod, "_post_pr_review") as mock_review:
            with patch.object(mod, "_post_pr_comment") as mock_comment:
                with patch.object(mod, "_send_chat_alert"):
                    mod._handle_phase3_outputs(1, "org/repo", 42, "http://pr", phase3_data)

        mock_review.assert_not_called()
        mock_comment.assert_called_once()
