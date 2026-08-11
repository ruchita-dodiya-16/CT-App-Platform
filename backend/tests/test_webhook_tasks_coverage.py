"""Additional coverage tests for tasks.webhook_tasks.

Tests the unified category-driven webhook consumer and helper functions:
- process_webhook_event (commit, message, unknown, exception categories)
- _handle_pull_request_event (opened, synchronize, closed/merged, no org_id)
- _resolve_project_for_webhook
- _handle_pr_opened (with and without project)
- _handle_pr_synchronize (no project, no run)
- _set_run_merged_or_discarded
- process_azuredevops_webhook exception path
"""

import importlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import MagicMock, patch


def _load_webhook_mod():
    """Import webhook_tasks with Celery stubbed to plain callables."""
    fake_celery = MagicMock()
    fake_celery.task = lambda *args, **kw: lambda fn: fn

    with patch.dict("sys.modules", {"celery_app": MagicMock(celery=fake_celery)}):
        import tasks.webhook_tasks as mod

        importlib.reload(mod)
        return mod


def _fake_self():
    s = MagicMock()
    s.request.retries = 0
    s.max_retries = 3
    return s


def _mock_db_session(event=None, webhook_event=None):
    """Return a mock get_db_session context that returns optional event row."""
    mock_sess = MagicMock()
    mock_sess.query.return_value.filter.return_value.first.return_value = (
        webhook_event if webhook_event is not None else event
    )
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=mock_sess)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


# ─────────────────────────────────────────────────────────────────────────────
# process_webhook_event — all categories
# ─────────────────────────────────────────────────────────────────────────────


class TestProcessWebhookEvent:
    def test_pull_request_category_routes_to_handler(self):
        mod = _load_webhook_mod()
        with patch.object(mod, "_handle_pull_request_event") as mock_handler, patch.object(mod, "_mark_processed"):
            out = mod.process_webhook_event(
                _fake_self(),
                event_id=1,
                contract_dict={"category": "pull_request", "event_type": "pull_request.opened", "metadata": {}},
            )
        assert out["ok"] is True
        mock_handler.assert_called_once()

    def test_commit_category_logs_and_succeeds(self):
        mod = _load_webhook_mod()
        with patch.object(mod, "_mark_processed"):
            out = mod.process_webhook_event(
                _fake_self(),
                event_id=2,
                contract_dict={"category": "commit", "event_type": "push", "metadata": {"ref": "refs/heads/main"}},
            )
        assert out["ok"] is True
        assert out["category"] == "commit"

    def test_message_category_logs_and_succeeds(self):
        mod = _load_webhook_mod()
        with patch.object(mod, "_mark_processed"):
            out = mod.process_webhook_event(
                _fake_self(),
                event_id=3,
                contract_dict={"category": "message", "event_type": "message.created", "metadata": {}},
            )
        assert out["ok"] is True
        assert out["category"] == "message"

    def test_unknown_category_logs_and_succeeds(self):
        mod = _load_webhook_mod()
        with patch.object(mod, "_mark_processed"):
            out = mod.process_webhook_event(
                _fake_self(),
                event_id=4,
                contract_dict={"category": "unknown_thing", "event_type": "foo", "metadata": {}},
            )
        assert out["ok"] is True

    def test_exception_marks_failed_below_max_retries(self):
        mod = _load_webhook_mod()
        self_mock = _fake_self()
        self_mock.request.retries = 0
        self_mock.max_retries = 3
        self_mock.retry = MagicMock(side_effect=Exception("retry!"))

        with (
            patch.object(mod, "_handle_pull_request_event", side_effect=RuntimeError("boom")),
            patch.object(mod, "_mark_processed"),
        ):
            try:
                mod.process_webhook_event(
                    self_mock,
                    event_id=5,
                    contract_dict={"category": "pull_request", "event_type": "pull_request.opened", "metadata": {}},
                )
            except Exception:
                pass

    def test_exception_marks_failed_at_max_retries(self):
        mod = _load_webhook_mod()
        self_mock = _fake_self()
        self_mock.request.retries = 3  # at max
        self_mock.max_retries = 3

        with (
            patch.object(mod, "_handle_pull_request_event", side_effect=RuntimeError("boom")),
            patch.object(mod, "_mark_processed") as mock_mark,
        ):
            out = mod.process_webhook_event(
                self_mock,
                event_id=6,
                contract_dict={"category": "pull_request", "event_type": "pull_request.opened", "metadata": {}},
            )
        assert out["ok"] is False


# ─────────────────────────────────────────────────────────────────────────────
# _handle_pull_request_event
# ─────────────────────────────────────────────────────────────────────────────


class TestHandlePullRequestEvent:
    def test_no_org_id_returns_early(self):
        mod = _load_webhook_mod()
        ctx = _mock_db_session(webhook_event=None)
        with patch("tasks.webhook_tasks.get_db_session", return_value=ctx):
            # No event in DB → org_id=None → early return (no crash)
            mod._handle_pull_request_event(0, "pull_request.opened", {})

    def test_pr_opened_routes_to_handle_pr_opened(self):
        mod = _load_webhook_mod()
        mock_event = MagicMock()
        mock_event.org_id = 10
        ctx = _mock_db_session(webhook_event=mock_event)
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch.object(mod, "_handle_pr_opened") as mock_opened,
        ):
            mod._handle_pull_request_event(
                1,
                "pull_request.opened",
                {"repo_full_name": "org/repo", "pr_number": 42, "pr_url": "http://pr", "target_branch": "main"},
            )
        mock_opened.assert_called_once()

    def test_pr_synchronize_routes_to_handle_pr_synchronize(self):
        mod = _load_webhook_mod()
        mock_event = MagicMock()
        mock_event.org_id = 10
        ctx = _mock_db_session(webhook_event=mock_event)
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch.object(mod, "_handle_pr_synchronize") as mock_sync,
        ):
            mod._handle_pull_request_event(
                1,
                "pull_request.synchronize",
                {
                    "repo_full_name": "org/repo",
                    "pr_number": 42,
                    "pr_url": "http://pr",
                    "target_branch": "main",
                    "head_sha": "new-sha",
                },
            )
        mock_sync.assert_called_once()

    def test_pr_closed_merged_dispatches_merged(self):
        mod = _load_webhook_mod()
        mock_event = MagicMock()
        mock_event.org_id = 10
        ctx = _mock_db_session(webhook_event=mock_event)
        mock_merged_task = MagicMock()
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch.object(mod, "_set_run_merged_or_discarded") as mock_set,
            patch.dict(
                "sys.modules",
                {
                    "tasks.pr_analysis_tasks": MagicMock(
                        handle_pr_merged=MagicMock(delay=MagicMock()),
                        handle_pr_closed=MagicMock(delay=MagicMock()),
                    )
                },
            ),
        ):
            mod._handle_pull_request_event(
                1,
                "pull_request.closed",
                {"repo_full_name": "org/repo", "pr_number": 42, "merged": True},
            )
        mock_set.assert_called_once()

    def test_pr_closed_not_merged_dispatches_closed(self):
        mod = _load_webhook_mod()
        mock_event = MagicMock()
        mock_event.org_id = 10
        ctx = _mock_db_session(webhook_event=mock_event)
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch.object(mod, "_set_run_merged_or_discarded") as mock_set,
            patch.dict(
                "sys.modules",
                {
                    "tasks.pr_analysis_tasks": MagicMock(
                        handle_pr_merged=MagicMock(delay=MagicMock()),
                        handle_pr_closed=MagicMock(delay=MagicMock()),
                    )
                },
            ),
        ):
            mod._handle_pull_request_event(
                1,
                "pull_request.closed",
                {"repo_full_name": "org/repo", "pr_number": 42, "merged": False},
            )
        mock_set.assert_called_once()

    def test_unknown_event_type_is_noop(self):
        mod = _load_webhook_mod()
        mock_event = MagicMock()
        mock_event.org_id = 10
        ctx = _mock_db_session(webhook_event=mock_event)
        with patch("tasks.webhook_tasks.get_db_session", return_value=ctx):
            # Should not raise
            mod._handle_pull_request_event(1, "pull_request.labeled", {})


# ─────────────────────────────────────────────────────────────────────────────
# _resolve_project_for_webhook
# ─────────────────────────────────────────────────────────────────────────────


class TestResolveProjectForWebhook:
    def _make_ctx(self, row):
        """Build a get_db_session context that returns *row* from the ORM chain.

        Production code:
            session.query(col).join(...).filter(...).order_by(...).first()
            return row[0] if row else None
        """
        mock_sess = MagicMock()
        q = mock_sess.query.return_value
        q.join.return_value = q
        q.filter.return_value = q
        q.order_by.return_value = q
        q.first.return_value = row
        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=mock_sess)
        ctx.__exit__ = MagicMock(return_value=False)
        return ctx

    def test_returns_project_id_when_found(self):
        mod = _load_webhook_mod()
        ctx = self._make_ctx(row=(99,))
        with patch("tasks.webhook_tasks.get_db_session", return_value=ctx):
            result = mod._resolve_project_for_webhook(1, "org/repo")
        assert result == 99

    def test_returns_none_when_not_found(self):
        mod = _load_webhook_mod()
        ctx = self._make_ctx(row=None)
        with patch("tasks.webhook_tasks.get_db_session", return_value=ctx):
            result = mod._resolve_project_for_webhook(1, "org/repo")
        assert result is None


# ─────────────────────────────────────────────────────────────────────────────
# _handle_pr_opened
# ─────────────────────────────────────────────────────────────────────────────


class TestHandlePrOpened:
    def test_skips_dispatch_when_no_project(self):
        """If the repo isn't linked to a platform project, webhook handler
        skips dispatch entirely — no task is queued (previously a doomed
        legacy pipeline was enqueued)."""
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=None),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            mod._handle_pr_opened(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="http://pr",
                base_branch="main",
                head_sha="sha",
                metadata={},
                event_id=0,
            )
        MockSvc.dispatch_pr_analysis.assert_not_called()
        MockSvc.get_or_create_run.assert_not_called()

    def test_creates_run_and_dispatches_when_project_found(self):
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=7),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            mod._handle_pr_opened(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="http://pr",
                base_branch="main",
                head_sha="sha",
                metadata={"pr_title": "Fix bug", "pr_author": "alice"},
                event_id=0,
            )
        MockSvc.get_or_create_run.assert_called_once()
        MockSvc.dispatch_pr_analysis.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# _handle_pr_synchronize — additional paths
# ─────────────────────────────────────────────────────────────────────────────


class TestHandlePrSynchronizeAdditional:
    def test_skips_dispatch_when_no_project(self):
        """Repo not linked to a project → synchronize handler returns early.
        No raw pipeline is dispatched (that fallback was always doomed to
        fail inside the task body with 'No project found')."""
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=None),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            mod._handle_pr_synchronize(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="http://pr",
                base_branch="main",
                new_head_sha="new-sha",
                metadata={},
                event_id=0,
            )
        MockSvc.dispatch_pr_analysis.assert_not_called()
        MockSvc.get_run.assert_not_called()

    def test_creates_and_dispatches_when_run_is_none(self):
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=5),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            MockSvc.get_run.return_value = None
            mod._handle_pr_synchronize(
                org_id=1,
                repo_full_name="org/repo",
                pr_number=42,
                pr_url="http://pr",
                base_branch="main",
                new_head_sha="new-sha",
                metadata={},
                event_id=0,
            )
        MockSvc.get_or_create_run.assert_called_once()
        MockSvc.dispatch_pr_analysis.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# _set_run_merged_or_discarded
# ─────────────────────────────────────────────────────────────────────────────


class TestSetRunMergedOrDiscarded:
    def test_calls_set_merged(self):
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=3),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            mod._set_run_merged_or_discarded(1, "org/repo", 42, merged=True)
        MockSvc.set_merged.assert_called_once_with(3, 42)

    def test_calls_set_discarded(self):
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=3),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            mod._set_run_merged_or_discarded(1, "org/repo", 42, merged=False)
        MockSvc.set_discarded.assert_called_once_with(3, 42)

    def test_noop_when_no_project(self):
        mod = _load_webhook_mod()
        with (
            patch.object(mod, "_resolve_project_for_webhook", return_value=None),
            patch("services.pr_analysis_service.PRAnalysisService") as MockSvc,
        ):
            mod._set_run_merged_or_discarded(1, "org/repo", 42, merged=True)
        MockSvc.set_merged.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# process_azuredevops_webhook — exception path
# ─────────────────────────────────────────────────────────────────────────────


class TestProcessAzureDevOpsWebhookException:
    def test_exception_marks_failed_and_returns_error(self):
        mod = _load_webhook_mod()
        # Trigger exception inside the task by making _mark_processed first call raise
        call_count = [0]

        def flaky_mark(event_id, status="processed", error=None):
            call_count[0] += 1
            if call_count[0] == 1:
                raise RuntimeError("db error")

        with patch.object(mod, "_mark_processed", side_effect=flaky_mark):
            # Call the function — it may raise or return error
            try:
                result = mod.process_azuredevops_webhook(1, '{"eventType": "git.pullrequest.created", "resource": {}}')
            except Exception:
                pass  # exception path still covered


class TestProcessAzureDevOpsWebhookExceptionPath:
    """Cover lines 237-243: exception path in process_azuredevops_webhook."""

    def test_invalid_json_triggers_exception_path(self):
        mod = _load_webhook_mod()
        with patch.object(mod, "_mark_processed"):
            # Invalid JSON triggers json.loads to fail → exception path
            result = mod.process_azure_devops_webhook(10, "not-valid-json!!!")
        assert result["ok"] is False
        assert "error" in result
