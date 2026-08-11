"""Coverage tests for metrics Celery tasks and intelligence tasks.

All tasks are called directly (Celery tasks are plain Python callables).
Database + service calls are mocked so no real I/O occurs.
"""

from __future__ import annotations

from unittest.mock import MagicMock, call, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _mock_db(active_org_ids: list[int] | None = None):
    """Return a mock SessionLocal instance whose query chain yields org rows."""
    db = MagicMock()
    rows = [(oid,) for oid in (active_org_ids or [])]
    db.query.return_value.filter.return_value.distinct.return_value.all.return_value = rows
    return db


def _patch_session(db: MagicMock, module: str = "database.db"):
    """Context manager patching SessionLocal to return *db*."""
    return patch(f"{module}.SessionLocal", return_value=db)


# ===========================================================================
# tasks/metrics_tasks.py
# ===========================================================================


class TestFlushTraceBuffer:
    def test_no_pending_returns_early(self):
        from tasks.metrics_tasks import flush_trace_buffer

        with patch("services.cache.trace_buffer.pending_count", return_value=0):
            result = flush_trace_buffer()
        assert result == {"flushed": 0, "pending_before": 0}

    def test_flushes_when_pending(self):
        from tasks.metrics_tasks import flush_trace_buffer

        db = MagicMock()
        with (
            patch("services.cache.trace_buffer.pending_count", side_effect=[5, 0]),
            patch("services.cache.trace_buffer.drain_to_db", return_value=5),
            patch("database.db.SessionLocal", return_value=db),
        ):
            result = flush_trace_buffer()
        assert result["flushed"] == 5
        assert result["pending_before"] == 5


class TestPrewarmMetricsCache:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import prewarm_metrics_cache

        db = _mock_db([])
        with _patch_session(db):
            result = prewarm_metrics_cache()
        assert result["orgs"] == 0

    def test_with_active_org(self):
        from tasks.metrics_tasks import prewarm_metrics_cache

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.cache.metrics_cache.prewarm_standard_windows",
                return_value={"1d": 5},
            ),
        ):
            result = prewarm_metrics_cache()
        assert result["orgs"] == 1
        assert "1" in result.get("detail", {})

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import prewarm_metrics_cache

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.cache.metrics_cache.prewarm_standard_windows",
                side_effect=RuntimeError("boom"),
            ),
        ):
            result = prewarm_metrics_cache()
        assert result["orgs"] == 1


class TestMaterializeMetrics:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import materialize_metrics

        db = _mock_db([])
        with _patch_session(db):
            result = materialize_metrics()
        assert result == {"orgs": 0, "snapshots": 0}

    def test_with_active_org(self):
        from tasks.metrics_tasks import materialize_metrics

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.engineering_metrics.materialize_all",
                return_value=4,
            ),
        ):
            result = materialize_metrics()
        assert result["orgs"] == 1
        assert result["snapshots"] == 4

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import materialize_metrics

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.engineering_metrics.materialize_all",
                side_effect=ValueError("fail"),
            ),
        ):
            result = materialize_metrics()
        assert result["orgs"] == 1
        assert result["snapshots"] == 0


class TestRunWasteScanTask:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import run_waste_scan_task

        db = _mock_db([])
        with _patch_session(db):
            result = run_waste_scan_task()
        assert result == {"orgs": 0, "patterns": 0}

    def test_with_active_org_no_patterns(self):
        from tasks.metrics_tasks import run_waste_scan_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch("services.metrics.waste_detection.run_waste_scan", return_value=[]),
        ):
            result = run_waste_scan_task()
        assert result["patterns"] == 0

    def test_with_active_org_has_patterns(self):
        from tasks.metrics_tasks import run_waste_scan_task

        pattern = MagicMock()
        pattern.to_dict.return_value = {"pattern_name": "retry_storm"}
        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.waste_detection.run_waste_scan",
                return_value=[pattern],
            ),
        ):
            result = run_waste_scan_task()
        assert result["patterns"] == 1

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import run_waste_scan_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.waste_detection.run_waste_scan",
                side_effect=RuntimeError("db error"),
            ),
        ):
            result = run_waste_scan_task()
        assert result["orgs"] == 1


class TestInferOutcomesTask:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import infer_outcomes_task

        db = _mock_db([])
        with _patch_session(db):
            result = infer_outcomes_task()
        assert result == {"orgs": 0, "updated": 0}

    def test_with_active_org(self):
        from tasks.metrics_tasks import infer_outcomes_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.outcome_inference_sequences.infer_outcomes_from_sequences",
                return_value=7,
            ),
        ):
            result = infer_outcomes_task()
        assert result["updated"] == 7

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import infer_outcomes_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.outcome_inference_sequences.infer_outcomes_from_sequences",
                side_effect=RuntimeError("fail"),
            ),
        ):
            result = infer_outcomes_task()
        assert result["orgs"] == 1


class TestCleanupStaleSessions:
    def test_returns_stale_count(self):
        from tasks.metrics_tasks import cleanup_stale_sessions

        db = MagicMock()
        mock_target = "services.metrics.session_manager.mark_stale_sessions"
        with (
            patch("database.db.SessionLocal", return_value=db),
            patch(mock_target, return_value=3) as mock_mark,
        ):
            result = cleanup_stale_sessions()
        assert result == {"stale_count": 3}
        # db must be passed as a keyword arg; mark_stale_sessions uses bare * (keyword-only).
        mock_mark.assert_called_once_with(db=db)

    def test_mark_stale_sessions_positional_call_raises(self):
        """Guard: positional db arg must be rejected (keyword-only contract)."""
        from services.metrics.session_manager import mark_stale_sessions

        with pytest.raises(TypeError, match="positional"):
            mark_stale_sessions(MagicMock())  # type: ignore[call-arg]


class TestBackfillPRLineage:
    def test_no_prs_to_check(self):
        from tasks.metrics_tasks import backfill_pr_lineage

        db = MagicMock()
        # Make the PRAnalysisRun query return empty list
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = []
        db.query.return_value.distinct.return_value.subquery.return_value = MagicMock()
        with patch("database.db.SessionLocal", return_value=db):
            result = backfill_pr_lineage()
        assert result["checked"] == 0
        assert result["linked"] == 0

    def test_pr_linked_successfully(self):
        from tasks.metrics_tasks import backfill_pr_lineage

        pr = MagicMock()
        pr.id = 10
        pr.org_id = 1

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [pr]
        db.query.return_value.distinct.return_value.subquery.return_value = MagicMock()

        link = MagicMock()
        with (
            patch("database.db.SessionLocal", return_value=db),
            patch("services.metrics.pr_lineage_service.build_lineage", return_value=link),
        ):
            result = backfill_pr_lineage()
        assert result["checked"] == 1
        assert result["linked"] == 1

    def test_pr_link_exception_is_swallowed(self):
        from tasks.metrics_tasks import backfill_pr_lineage

        pr = MagicMock()
        pr.id = 10
        pr.org_id = 1

        db = MagicMock()
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [pr]
        db.query.return_value.distinct.return_value.subquery.return_value = MagicMock()

        with (
            patch("database.db.SessionLocal", return_value=db),
            patch(
                "services.metrics.pr_lineage_service.build_lineage",
                side_effect=RuntimeError("fail"),
            ),
        ):
            result = backfill_pr_lineage()
        assert result["checked"] == 1
        assert result["linked"] == 0


class TestCorrelateTracesTask:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import correlate_traces_task

        db = _mock_db([])
        with _patch_session(db):
            result = correlate_traces_task()
        assert result == {"orgs": 0, "correlated": 0}

    def test_with_active_org(self):
        from tasks.metrics_tasks import correlate_traces_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch("services.metrics.trace_correlation.correlate_period", return_value=3),
        ):
            result = correlate_traces_task()
        assert result["correlated"] == 3

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import correlate_traces_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.trace_correlation.correlate_period",
                side_effect=RuntimeError("fail"),
            ),
        ):
            result = correlate_traces_task()
        assert result["orgs"] == 1


class TestCheckCodeSurvivalTask:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import check_code_survival_task

        db = _mock_db([])
        with _patch_session(db):
            result = check_code_survival_task()
        assert result == {"orgs": 0, "updated": 0}

    def test_with_active_org(self):
        from tasks.metrics_tasks import check_code_survival_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch("services.metrics.code_survival.check_survival_batch", return_value=2),
        ):
            result = check_code_survival_task()
        # 3 age_days iterations × 2 updated = 6
        assert result["updated"] == 6

    def test_org_exception_per_age_is_swallowed(self):
        from tasks.metrics_tasks import check_code_survival_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "services.metrics.code_survival.check_survival_batch",
                side_effect=RuntimeError("fail"),
            ),
        ):
            result = check_code_survival_task()
        assert result["orgs"] == 1
        assert result["updated"] == 0


class TestSendWeeklyDigestTask:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import send_weekly_digest_task

        db = _mock_db([])
        with _patch_session(db):
            result = send_weekly_digest_task()
        assert result == {"orgs": 0, "sent": 0}

    def test_no_webhook_no_send(self):
        """When no webhook/email configured, digest is built but not delivered."""
        from tasks.metrics_tasks import send_weekly_digest_task

        db = _mock_db([1])
        bundle = MagicMock()
        with (
            _patch_session(db),
            patch("reporting.ai_engineering_digest.build_weekly_digest", return_value=bundle),
            patch("reporting.ai_engineering_digest.deliver_digest") as mock_deliver,
            patch.dict("os.environ", {}, clear=False),
        ):
            import os

            os.environ.pop("SLACK_DIGEST_WEBHOOK_URL", None)
            os.environ.pop("DIGEST_EMAIL_RECIPIENTS", None)
            result = send_weekly_digest_task()
        assert result["orgs"] == 1
        assert result["sent"] == 1
        mock_deliver.assert_not_called()

    def test_with_slack_webhook(self):
        from tasks.metrics_tasks import send_weekly_digest_task

        db = _mock_db([1])
        bundle = MagicMock()
        with (
            _patch_session(db),
            patch("reporting.ai_engineering_digest.build_weekly_digest", return_value=bundle),
            patch("reporting.ai_engineering_digest.deliver_digest") as mock_deliver,
            patch.dict("os.environ", {"SLACK_DIGEST_WEBHOOK_URL": "https://hooks.slack.com/test"}),
        ):
            result = send_weekly_digest_task()
        assert result["sent"] == 1
        mock_deliver.assert_called_once()

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import send_weekly_digest_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "reporting.ai_engineering_digest.build_weekly_digest",
                side_effect=RuntimeError("fail"),
            ),
        ):
            result = send_weekly_digest_task()
        assert result["orgs"] == 1
        assert result["sent"] == 0


class TestSendMonthlyReportTask:
    def test_no_active_orgs(self):
        from tasks.metrics_tasks import send_monthly_report_task

        db = _mock_db([])
        with _patch_session(db):
            result = send_monthly_report_task()
        assert result == {"orgs": 0, "sent": 0}

    def test_with_email_recipients(self):
        from tasks.metrics_tasks import send_monthly_report_task

        db = _mock_db([1])
        bundle = MagicMock()
        with (
            _patch_session(db),
            patch("reporting.ai_engineering_digest.build_monthly_report", return_value=bundle),
            patch("reporting.ai_engineering_digest.deliver_digest") as mock_deliver,
            patch.dict("os.environ", {"DIGEST_EMAIL_RECIPIENTS": "cto@acme.com,vp@acme.com"}),
        ):
            result = send_monthly_report_task()
        assert result["sent"] == 1
        mock_deliver.assert_called_once()

    def test_org_exception_is_swallowed(self):
        from tasks.metrics_tasks import send_monthly_report_task

        db = _mock_db([1])
        with (
            _patch_session(db),
            patch(
                "reporting.ai_engineering_digest.build_monthly_report",
                side_effect=RuntimeError("fail"),
            ),
        ):
            result = send_monthly_report_task()
        assert result["orgs"] == 1
        assert result["sent"] == 0


# ===========================================================================
# tasks/metrics_intelligence_tasks.py
# ===========================================================================


class TestRunPromptIntentEnrichment:
    def test_deterministic_result_returns_early(self):
        from tasks.metrics_intelligence_tasks import run_prompt_intent_enrichment

        with patch(
            "services.metrics.prompt_classifier.classify_intent_with_ai",
            return_value={
                "source": "deterministic",
                "intent": "code_gen",
                "intent_confidence": 1.0,
                "complexity": "low",
            },
        ):
            run_prompt_intent_enrichment(trace_id=1, prompt="add a function")
        # No exception = pass

    def test_ai_result_calls_update(self):
        from tasks.metrics_intelligence_tasks import run_prompt_intent_enrichment

        ai_result = {
            "source": "ai",
            "intent": "refactor",
            "intent_confidence": 0.9,
            "complexity": "medium",
        }
        with (
            patch("services.metrics.prompt_classifier.classify_intent_with_ai", return_value=ai_result),
            patch("tasks.metrics_intelligence_tasks._update_trace_intent") as mock_update,
        ):
            run_prompt_intent_enrichment(trace_id=5, prompt="refactor this class")
        mock_update.assert_called_once_with(trace_id=5, intent="refactor", confidence=0.9, complexity="medium")

    def test_exception_is_swallowed(self):
        from tasks.metrics_intelligence_tasks import run_prompt_intent_enrichment

        with patch(
            "services.metrics.prompt_classifier.classify_intent_with_ai",
            side_effect=RuntimeError("LLM unavailable"),
        ):
            run_prompt_intent_enrichment(trace_id=1, prompt="test")
        # No exception propagated


class TestRunSessionEnrichment:
    def test_no_session_signals_returns_early(self):
        from tasks.metrics_intelligence_tasks import run_session_enrichment

        with patch("tasks.metrics_intelligence_tasks._collect_session_signals", return_value=None):
            run_session_enrichment(session_id=1, conversation_id="conv-1")
        # No exception

    def test_with_session_signals(self):
        from tasks.metrics_intelligence_tasks import run_session_enrichment

        signals = {
            "dominant_intent": "code_gen",
            "prompt_intents": ["code_gen"],
            "file_paths": ["/app/main.py"],
            "tool_names": ["edit_file"],
            "total_traces": 5,
            "total_tool_calls": 3,
            "total_file_edits": 2,
            "context_compactions": 0,
            "session_duration_ms": 60000,
            "composer_mode": "agent",
            "retry_count": 0,
            "stop_status": "completed",
            "org_feature_patterns": None,
            "prompt_texts": ["add auth"],
        }
        work_result = {"work_category": "feature", "work_summary": "Added auth", "effectiveness_score": 0.8}
        tag_result = {"feature_tags": ["AUTH-123"]}

        with (
            patch("tasks.metrics_intelligence_tasks._collect_session_signals", return_value=signals),
            patch("services.metrics.feature_tag_agent.enrich_session_work_classification", return_value=work_result),
            patch("services.metrics.feature_tag_agent.enrich_feature_tags", return_value=tag_result),
            patch("tasks.metrics_intelligence_tasks._update_session_enrichment") as mock_ses,
            patch("tasks.metrics_intelligence_tasks._update_trace_feature_tags") as mock_tags,
        ):
            run_session_enrichment(session_id=1, conversation_id="conv-1")

        mock_ses.assert_called_once()
        mock_tags.assert_called_once_with(conversation_id="conv-1", feature_tag="AUTH-123")

    def test_exception_is_swallowed(self):
        from tasks.metrics_intelligence_tasks import run_session_enrichment

        with patch(
            "tasks.metrics_intelligence_tasks._collect_session_signals",
            side_effect=RuntimeError("boom"),
        ):
            run_session_enrichment(session_id=1, conversation_id="conv-1")


def _make_get_db(db):
    """Return a new generator factory that yields *db* each call."""

    def _get_db():
        yield db

    return _get_db


class TestUpdateTraceIntent:
    def test_updates_trace_when_found(self):
        from tasks.metrics_intelligence_tasks import _update_trace_intent

        trace = MagicMock()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = trace

        with patch("database.session.get_db", _make_get_db(db)):
            _update_trace_intent(trace_id=1, intent="debug", confidence=0.85, complexity="high")

        assert trace.prompt_intent == "debug"
        assert trace.intent_confidence == 0.85
        db.commit.assert_called_once()

    def test_no_trace_found(self):
        from tasks.metrics_intelligence_tasks import _update_trace_intent

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with patch("database.session.get_db", _make_get_db(db)):
            _update_trace_intent(trace_id=999, intent="test", confidence=0.5, complexity="low")

        db.commit.assert_not_called()


class TestUpdateSessionEnrichment:
    def test_updates_session_when_found(self):
        from tasks.metrics_intelligence_tasks import _update_session_enrichment

        session = MagicMock()
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = session

        with patch("database.session.get_db", _make_get_db(db)):
            _update_session_enrichment(
                session_id=1,
                work_category="feature",
                work_summary="added login",
                effectiveness_score=0.9,
                feature_tags=["AUTH"],
            )

        assert session.work_category == "feature"
        db.commit.assert_called_once()

    def test_no_session_found(self):
        from tasks.metrics_intelligence_tasks import _update_session_enrichment

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with patch("database.session.get_db", _make_get_db(db)):
            _update_session_enrichment(
                session_id=999,
                work_category=None,
                work_summary=None,
                effectiveness_score=None,
                feature_tags=None,
            )

        db.commit.assert_not_called()


class TestUpdateTraceFeatureTags:
    def test_no_feature_tag_returns_early(self):
        from tasks.metrics_intelligence_tasks import _update_trace_feature_tags

        with patch("database.session.get_db") as mock_get_db:
            _update_trace_feature_tags(conversation_id="conv-1", feature_tag=None)
        mock_get_db.assert_not_called()

    def test_backfills_traces(self):
        from tasks.metrics_intelligence_tasks import _update_trace_feature_tags

        t1 = MagicMock()
        t2 = MagicMock()
        db = MagicMock()
        db.query.return_value.filter.return_value.all.return_value = [t1, t2]

        with patch("database.session.get_db", _make_get_db(db)):
            _update_trace_feature_tags(conversation_id="conv-1", feature_tag="AUTH-123")

        assert t1.feature_tag == "AUTH-123"
        assert t2.feature_tag == "AUTH-123"
        db.commit.assert_called_once()


class TestCollectSessionSignals:
    def test_session_not_found_returns_none(self):
        from tasks.metrics_intelligence_tasks import _collect_session_signals

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with patch("database.session.get_db", _make_get_db(db)):
            result = _collect_session_signals(session_id=999, conversation_id="conv-1")

        assert result is None

    def test_returns_signals_dict(self):
        from tasks.metrics_intelligence_tasks import _collect_session_signals

        session = MagicMock()
        session.org_id = 1
        session.dominant_intent = "code_gen"
        session.total_tool_calls = 5
        session.total_file_edits = 3
        session.context_compactions = 0
        session.session_duration_ms = 30000
        session.composer_mode = "agent"
        session.end_reason = "completed"

        trace = MagicMock()
        trace.prompt_intent = "code_gen"
        trace.event_type = "tool_call"
        trace.retry_of_trace_id = None
        trace.payload_summary = {"command": "fix bug", "file_path": "/app/main.py"}

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = session
        db.query.return_value.filter.return_value.order_by.return_value.limit.return_value.all.return_value = [trace]

        with patch("database.session.get_db", _make_get_db(db)):
            result = _collect_session_signals(session_id=1, conversation_id="conv-1")

        assert result is not None
        assert result["dominant_intent"] == "code_gen"
