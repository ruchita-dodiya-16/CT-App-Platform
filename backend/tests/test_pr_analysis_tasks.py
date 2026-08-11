"""Tests for PR analysis / baseline pipeline tasks.

Both tasks use ``ChainableTask`` as their base.  ``ChainableTask.__call__``
strips ``chain_*`` kwargs before invoking the task body and may dispatch a
follow-up task afterwards.  The tests below exercise the task *bodies* in
isolation (ChainableTask is bypassed) and separately verify that the correct
``chain_*`` kwargs are forwarded when ``run_baseline_analysis.delay`` is called.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch


def _load_mod():
    """Import pr_analysis_tasks with Celery + ChainableTask stubbed out."""
    fake_celery = MagicMock()
    # Make @celery.task(...) a transparent decorator so task functions remain
    # plain callables — no Celery machinery, no ChainableTask wrapping.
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


# ─────────────────────────────────────────────────────────────
# run_pr_analysis_pipeline — body tests
# ─────────────────────────────────────────────────────────────


def _fake_self():
    """Minimal task self mock for bind=True tasks."""
    s = MagicMock()
    s.request.retries = 0
    s.max_retries = 2
    return s


class TestRunPrAnalysisPipeline:
    """Tests exercise _run_pr_analysis_pipeline_inner directly to bypass
    the Redis distributed lock wrapper in run_pr_analysis_pipeline."""

    def test_no_project_returns_error(self):
        mod = _load_mod()
        with patch.object(mod, "_resolve_project_from_repo", return_value=None):
            out = mod._run_pr_analysis_pipeline_inner(_fake_self(), 1, "o/r", 1, "", "main", 0)
        assert out == {"ok": False, "error": "No project found for repository"}

    def test_no_baseline_fails_run_without_redispatching(self):
        """Task body no longer chains baseline — that's owned by
        PRAnalysisService.dispatch_pr_analysis. If we somehow enter the
        pipeline without a baseline, the run is marked FAILED instead of
        re-queueing (which was the duplicate dispatch path)."""
        mod = _load_mod()
        mock_delay = MagicMock()
        mod.run_baseline_analysis = MagicMock(delay=mock_delay)

        with (
            patch.object(mod, "_resolve_project_from_repo", return_value=42),
            patch.object(mod.ThreatModelService, "get_current_baseline", return_value=None),
            patch.object(mod, "_create_baseline_from_disk", return_value=None),
            patch.object(mod, "_update_run_status_failed") as mock_fail,
        ):
            out = mod._run_pr_analysis_pipeline_inner(_fake_self(), 1, "org/repo", 7, "http://pr", "main", 99)

        assert out["ok"] is False
        assert "No matching baseline" in out["error"]
        mock_delay.assert_not_called()
        mock_fail.assert_called_once()

    def test_with_baseline_runs_full_pipeline(self):
        mod = _load_mod()
        with patch.object(mod, "_resolve_project_from_repo", return_value=7):
            with patch.object(
                mod.ThreatModelService,
                "get_current_baseline",
                return_value=SimpleNamespace(version=1, base_branch="main", project_id=7),
            ):
                with patch.object(mod, "_fetch_pr_diff_for_org", return_value="diff"):
                    with patch.object(
                        mod,
                        "_load_baseline_artifacts",
                        return_value={"architecture_mermaid": "", "threat_model": {}, "validated_threat_model": {}},
                    ):
                        with patch("project_analysis.pr_orchestrator_agent.PRAnalysisOrchestratorAgent"):
                            with patch(
                                "integrations.agent_runner.run_phase3_safe",
                                return_value=MagicMock(success=False, data={}),
                            ):
                                out = mod._run_pr_analysis_pipeline_inner(_fake_self(), 1, "o/r", 3, "", "main", 0)
        assert out["ok"] is True

    def test_exception_returns_error(self):
        mod = _load_mod()
        with patch.object(mod, "_resolve_project_from_repo", side_effect=RuntimeError("db")):
            out = mod._run_pr_analysis_pipeline_inner(_fake_self(), 1, "o/r", 1, "", "main", 0)
        assert out == {"ok": False, "error": "db"}

    def test_no_baseline_does_not_call_delay_if_baseline_on_disk(self):
        """If _create_baseline_from_disk succeeds, we skip the deferred path."""
        mod = _load_mod()
        mock_delay = MagicMock()
        mod.run_baseline_analysis = MagicMock(delay=mock_delay)

        with patch.object(mod, "_resolve_project_from_repo", return_value=5):
            with patch.object(mod.ThreatModelService, "get_current_baseline", return_value=None):
                with patch.object(mod, "_create_baseline_from_disk", return_value=1):
                    with patch.object(mod, "_fetch_pr_diff_for_org", return_value=""):
                        with patch.object(
                            mod,
                            "_load_baseline_artifacts",
                            return_value={"architecture_mermaid": "", "threat_model": {}, "validated_threat_model": {}},
                        ):
                            with patch("project_analysis.pr_orchestrator_agent.PRAnalysisOrchestratorAgent"):
                                with patch(
                                    "integrations.agent_runner.run_phase3_safe",
                                    return_value=MagicMock(success=False, data={}),
                                ):
                                    out = mod._run_pr_analysis_pipeline_inner(_fake_self(), 1, "o/r", 2, "", "main", 0)

        mock_delay.assert_not_called()
        assert out["ok"] is True

    def test_branch_mismatch_fails_without_redispatching(self):
        mod = _load_mod()
        mock_delay = MagicMock()
        mod.run_baseline_analysis = MagicMock(delay=mock_delay)

        with (
            patch.object(mod, "_resolve_project_from_repo", return_value=42),
            patch.object(
                mod.ThreatModelService,
                "get_current_baseline",
                return_value=SimpleNamespace(version=3, base_branch="develop", project_id=42),
            ),
            patch.object(mod, "_create_baseline_from_disk", return_value=None),
            patch.object(mod, "_update_run_status_failed") as mock_fail,
        ):
            out = mod._run_pr_analysis_pipeline_inner(_fake_self(), 1, "org/repo", 7, "http://pr", "main", 99)

        assert out["ok"] is False
        mock_delay.assert_not_called()
        mock_fail.assert_called_once()


# ─────────────────────────────────────────────────────────────
# run_baseline_analysis — body tests
# ─────────────────────────────────────────────────────────────


class TestRunBaselineAnalysis:
    """Tests exercise run_baseline_analysis with _fake_self() for bind=True."""

    def test_delegates_to_impl_and_returns_result(self):
        mod = _load_mod()
        expected = {"ok": True, "project_id": 2, "job_id": "j"}
        with patch.object(mod, "_run_baseline_analysis_impl", return_value=expected) as impl:
            out = mod.run_baseline_analysis(_fake_self(), 1, 2, "j", repo_full_name="org/repo", base_branch="release")
        impl.assert_called_once_with(
            1,
            2,
            "j",
            repo_full_name="org/repo",
            base_branch="release",
        )
        assert out == expected

    def test_body_accepts_no_chain_kwargs(self):
        """run_baseline_analysis body signature has no chain_* params —
        ChainableTask strips them before the body is called."""
        mod = _load_mod()
        import inspect

        sig = inspect.signature(mod.run_baseline_analysis)
        assert "chain_next" not in sig.parameters
        assert "chain_context" not in sig.parameters

    def test_failure_result_propagated(self):
        mod = _load_mod()
        with patch.object(mod, "_run_baseline_analysis_impl", return_value={"ok": False, "error": "boom"}):
            out = mod.run_baseline_analysis(_fake_self(), 1, 2, "j")
        assert out == {"ok": False, "error": "boom"}


class TestHelpers:
    def test_create_baseline_from_disk_requires_matching_workspace_branch(self):
        mod = _load_mod()
        with patch.object(mod, "_workspace_matches_branch", return_value=False):
            with patch.object(mod, "_load_baseline_artifacts") as load_artifacts:
                with patch.object(mod.ThreatModelService, "create_initial_baseline") as create_baseline:
                    out = mod._create_baseline_from_disk(
                        7,
                        repo_full_name="org/repo",
                        base_branch="main",
                        org_id=3,
                    )
        assert out is None
        load_artifacts.assert_not_called()
        create_baseline.assert_not_called()

    def test_resolve_baseline_context_uses_first_repo_default_branch(self):
        mod = _load_mod()

        repo = SimpleNamespace(full_name="acme/app", default_branch="trunk")
        session = MagicMock()
        # Production chain: session.query().join().filter().order_by()
        # Make join() chain through to the same mock so subsequent .filter/.order_by
        # setup lands on the right object.
        query = session.query.return_value
        query.join.return_value = query
        query.filter.return_value.order_by.return_value.first.return_value = repo

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)

        with patch.object(mod, "get_db_session", return_value=ctx):
            repo_full_name, base_branch = mod._resolve_baseline_context(1, "", "")

        assert repo_full_name == "acme/app"
        assert base_branch == "trunk"

    def test_resolve_baseline_context_defaults_branch_when_repo_has_none(self):
        mod = _load_mod()

        repo = SimpleNamespace(full_name="acme/app", default_branch="")
        session = MagicMock()
        query = session.query.return_value
        query.join.return_value = query
        ordered = query.filter.return_value.order_by.return_value
        ordered.first.return_value = repo
        ordered.filter.return_value.first.return_value = repo

        ctx = MagicMock()
        ctx.__enter__ = MagicMock(return_value=session)
        ctx.__exit__ = MagicMock(return_value=False)

        with patch.object(mod, "get_db_session", return_value=ctx):
            _, base_branch = mod._resolve_baseline_context(1, "acme/app", "")

        assert base_branch == "main"

    def test_resolve_baseline_context_preserves_given_values(self):
        mod = _load_mod()
        with patch.object(mod, "get_db_session") as get_sess:
            out = mod._resolve_baseline_context(1, "acme/app", "release/1")
        assert out == ("acme/app", "release/1")
        get_sess.assert_not_called()

    def test_baseline_matches_branch_treats_empty_as_match(self):
        mod = _load_mod()
        baseline = SimpleNamespace(base_branch="", project_id=1, version=1)
        assert mod._baseline_matches_branch(baseline, "main") is True
        baseline2 = SimpleNamespace(base_branch="main", project_id=1, version=1)
        assert mod._baseline_matches_branch(baseline2, "") is True
        mismatch = SimpleNamespace(base_branch="develop", project_id=1, version=1)
        assert mod._baseline_matches_branch(mismatch, "main") is False

    def test_store_pr_assessment_forwards_base_branch(self):
        mod = _load_mod()
        with patch.object(mod.ThreatModelService, "store_pr_assessment") as store:
            mod._store_pr_assessment(
                project_id=9,
                pr_number=12,
                pr_url="http://pr",
                repo_full_name="org/repo",
                base_branch="release/1.0",
                baseline_version=2,
                pr_result={"findings": []},
                phase3_data={
                    "drift": {"added": []},
                    "recommendation": {"action": "review"},
                },
            )

        assert store.call_args.kwargs["base_branch"] == "release/1.0"


# ─────────────────────────────────────────────────────────────
# run_pr_analysis_pipeline — Redis lock wrapper
# ─────────────────────────────────────────────────────────────


class TestRunPrAnalysisPipelineWithLock:
    """Tests for the outer run_pr_analysis_pipeline that wraps the inner function
    with a distributed Redis lock."""

    def test_lock_acquired_runs_inner(self):
        mod = _load_mod()
        from contextlib import contextmanager

        @contextmanager
        def fake_lock(key, timeout=None, blocking_timeout=None):
            yield

        with (
            patch.object(mod, "redis_lock", fake_lock),
            patch.object(mod, "_run_pr_analysis_pipeline_inner", return_value={"ok": True}) as mock_inner,
        ):
            out = mod.run_pr_analysis_pipeline(_fake_self(), 1, "org/repo", 42, "http://pr", "main")
        assert out["ok"] is True
        mock_inner.assert_called_once()

    def test_lock_not_acquired_returns_already_running(self):
        mod = _load_mod()
        from contextlib import contextmanager

        @contextmanager
        def raise_lock_not_acquired(key, **kw):
            raise mod.LockNotAcquired("already running")
            yield

        with patch.object(mod, "redis_lock", raise_lock_not_acquired):
            out = mod.run_pr_analysis_pipeline(_fake_self(), 1, "org/repo", 42, "http://pr", "main")
        assert out["ok"] is False
        assert out["status"] == "analysis_already_running"


# ─────────────────────────────────────────────────────────────
# handle_pr_merged and handle_pr_closed
# ─────────────────────────────────────────────────────────────


class TestHandlePrMergedAndClosed:
    def test_handle_pr_merged_no_project(self):
        mod = _load_mod()
        with patch.object(mod, "_resolve_project_from_repo", return_value=None):
            result = mod.handle_pr_merged(1, "org/repo", 42)
        assert result is None  # returns early

    def test_handle_pr_merged_success(self):
        mod = _load_mod()
        with (
            patch.object(mod, "_resolve_project_from_repo", return_value=7),
            patch.object(mod.ThreatModelService, "merge_pr_into_baseline", return_value={"ok": True, "new_version": 2}),
        ):
            mod.handle_pr_merged(1, "org/repo", 42)  # No exception

    def test_handle_pr_merged_failure(self):
        mod = _load_mod()
        with (
            patch.object(mod, "_resolve_project_from_repo", return_value=7),
            patch.object(
                mod.ThreatModelService,
                "merge_pr_into_baseline",
                return_value={"ok": False, "error": "baseline not found"},
            ),
        ):
            mod.handle_pr_merged(1, "org/repo", 42)  # Logs warning, no exception

    def test_handle_pr_closed_no_project(self):
        mod = _load_mod()
        with patch.object(mod, "_resolve_project_from_repo", return_value=None):
            result = mod.handle_pr_closed(1, "org/repo", 42)
        assert result is None

    def test_handle_pr_closed_discards_assessment(self):
        mod = _load_mod()
        with (
            patch.object(mod, "_resolve_project_from_repo", return_value=5),
            patch.object(mod.ThreatModelService, "discard_pr_assessment") as mock_discard,
        ):
            mod.handle_pr_closed(1, "org/repo", 42)
        mock_discard.assert_called_once_with(5, 42)


# ─────────────────────────────────────────────────────────────
# _get_or_create_event_loop — closed loop path
# ─────────────────────────────────────────────────────────────


class TestGetOrCreateEventLoop:
    def test_creates_new_loop_when_current_is_closed(self):
        mod = _load_mod()
        import asyncio

        closed_loop = asyncio.new_event_loop()
        closed_loop.close()
        with patch("asyncio.get_event_loop", return_value=closed_loop):
            loop = mod._get_or_create_event_loop()
        assert not loop.is_closed()
        loop.close()


# ─────────────────────────────────────────────────────────────
# _fetch_pr_diff_for_org
# ─────────────────────────────────────────────────────────────


class TestFetchPrDiffForOrg:
    def test_returns_empty_when_no_vcs_token(self):
        mod = _load_mod()
        mock_loop = MagicMock()
        mock_loop.run_until_complete.return_value = None
        with patch.object(mod, "_get_or_create_event_loop", return_value=mock_loop):
            result = mod._fetch_pr_diff_for_org(1, "org/repo", 42)
        assert result == ""

    def test_returns_empty_for_invalid_repo_name(self):
        mod = _load_mod()
        mock_loop = MagicMock()
        mock_loop.run_until_complete.return_value = "tok"
        with patch.object(mod, "_get_or_create_event_loop", return_value=mock_loop):
            result = mod._fetch_pr_diff_for_org(1, "badname", 42)
        assert result == ""

    def test_returns_diff_on_success(self):
        mod = _load_mod()
        mock_loop = MagicMock()
        # First call: get_valid_token → "tok"; second call: fetch_pr_diff → "diff content"
        mock_loop.run_until_complete.side_effect = ["tok", "diff content"]
        with patch.object(mod, "_get_or_create_event_loop", return_value=mock_loop):
            result = mod._fetch_pr_diff_for_org(1, "org/repo", 42)
        assert result == "diff content"

    def test_returns_empty_on_exception(self):
        mod = _load_mod()
        mock_loop = MagicMock()
        mock_loop.run_until_complete.side_effect = Exception("vcs error")
        with patch.object(mod, "_get_or_create_event_loop", return_value=mock_loop):
            result = mod._fetch_pr_diff_for_org(1, "org/repo", 42)
        assert result == ""


# ─────────────────────────────────────────────────────────────
# _load_baseline_artifacts
# ─────────────────────────────────────────────────────────────


class TestLoadBaselineArtifacts:
    def test_returns_empty_when_no_workspace(self, tmp_path):
        mod = _load_mod()
        with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
            result = mod._load_baseline_artifacts(1)
        assert result["architecture_mermaid"] == ""
        assert result["threat_model"] == {}

    def test_reads_existing_mermaid_file(self, tmp_path):
        mod = _load_mod()
        (tmp_path / "architecture.mmd").write_text("graph TD; A-->B")
        with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
            result = mod._load_baseline_artifacts(1)
        assert result["architecture_mermaid"] == "graph TD; A-->B"

    def test_reads_threat_model_json(self, tmp_path):
        mod = _load_mod()
        import json

        (tmp_path / "threat_model.json").write_text(json.dumps({"threats": []}))
        with patch("project_analysis.workspace.analysis_root", return_value=tmp_path):
            result = mod._load_baseline_artifacts(1)
        assert result["threat_model"] == {"threats": []}


# ─────────────────────────────────────────────────────────────
# _send_chat_alert
# ─────────────────────────────────────────────────────────────


class TestSendChatAlert:
    def test_no_full_message_is_noop(self):
        mod = _load_mod()
        phase3_data = {"slack_alert": {"full_message": ""}}
        mod._send_chat_alert(1, phase3_data, "http://pr", "review")  # Should not raise

    def test_sends_alert_on_success(self):
        mod = _load_mod()
        import asyncio

        async def fake_notify(**kwargs):
            return {"ok": True}

        phase3_data = {
            "slack_alert": {
                "full_message": "Security Alert!",
                "headline": "Heads up",
                "repo_name": "org/repo",
                "findings_summary": "1 finding",
            }
        }
        with patch(
            "services.chat_integration_service.ChatIntegrationService.notify_security_alert", return_value=fake_notify()
        ):
            mod._send_chat_alert(1, phase3_data, "http://pr", "escalate")

    def test_handles_exception_gracefully(self):
        mod = _load_mod()
        phase3_data = {
            "slack_alert": {
                "full_message": "Alert!",
                "headline": "Heads up",
                "repo_name": "org/repo",
                "findings_summary": "",
            }
        }
        with patch(
            "services.chat_integration_service.ChatIntegrationService.notify_security_alert",
            side_effect=Exception("chat error"),
        ):
            mod._send_chat_alert(1, phase3_data, "http://pr", "review")  # Must not raise
