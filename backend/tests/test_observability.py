"""Tests for observability modules: tracing, sentry, posthog, ai_observability."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import ANY, MagicMock, patch

import pytest

from core.config import get_settings

# ---------------------------------------------------------------------------
# tracing.py
# ---------------------------------------------------------------------------


class TestTracing:
    def setup_method(self):
        get_settings.cache_clear()
        import observability.tracing as mod

        mod._initialized = False
        mod._tracer = None

    def teardown_method(self):
        get_settings.cache_clear()

    @patch.dict(os.environ, {"OBSERVABILITY_BACKEND": "logfire", "LOGFIRE_TOKEN": "tok"})
    @patch("observability.tracing.logger")
    def test_setup_logfire_backend(self, mock_logger):
        import observability.tracing as mod

        mock_logfire = MagicMock()
        mock_trace = MagicMock()
        with patch.dict(
            "sys.modules", {"logfire": mock_logfire, "opentelemetry": MagicMock(), "opentelemetry.trace": mock_trace}
        ):
            mod._setup_logfire("test-svc")
        mock_logfire.configure.assert_called_once()
        mock_logfire.instrument_httpx.assert_called_once()

    @patch.dict(os.environ, {"OBSERVABILITY_BACKEND": "otel"})
    def test_setup_otel_backend(self):
        import observability.tracing as mod

        with patch("observability.tracing._setup_otel") as m:
            mod.setup_tracing("svc")
            m.assert_called_once_with("svc")

    @patch.dict(os.environ, {"OBSERVABILITY_BACKEND": "unknown"})
    @patch("observability.tracing.logger")
    def test_setup_unknown_backend_warns(self, mock_logger):
        import observability.tracing as mod

        mod.setup_tracing("svc")
        mock_logger.warning.assert_called()

    def test_setup_tracing_idempotent(self):
        import observability.tracing as mod

        mod._initialized = True
        with patch("observability.tracing._setup_logfire") as m:
            mod.setup_tracing("svc")
            m.assert_not_called()

    def test_get_tracer_returns_none_initially(self):
        from observability.tracing import get_tracer

        assert get_tracer() is None

    @patch.dict(os.environ, {"OBSERVABILITY_BACKEND": "logfire"})
    def test_instrument_fastapi_logfire(self):
        mock_logfire = MagicMock()
        app = MagicMock()
        with patch.dict("sys.modules", {"logfire": mock_logfire}):
            from observability.tracing import instrument_fastapi_app

            instrument_fastapi_app(app)
        mock_logfire.instrument_fastapi.assert_called_once_with(app)

    @patch.dict(os.environ, {"OBSERVABILITY_BACKEND": "otel"})
    def test_instrument_fastapi_otel(self):
        mock_inst = MagicMock()
        app = MagicMock()
        with patch.dict(
            "sys.modules",
            {
                "opentelemetry.instrumentation.fastapi": mock_inst,
            },
        ):
            mock_inst.FastAPIInstrumentor = MagicMock()
            from observability.tracing import instrument_fastapi_app

            instrument_fastapi_app(app)
            mock_inst.FastAPIInstrumentor.instrument_app.assert_called_once_with(app)


# ---------------------------------------------------------------------------
# sentry.py
# ---------------------------------------------------------------------------


class TestSentry:
    def setup_method(self):
        get_settings.cache_clear()
        import observability.sentry as mod

        mod._initialized = False

    def teardown_method(self):
        get_settings.cache_clear()

    @patch.dict(os.environ, {"SENTRY_DSN": ""}, clear=False)
    def test_setup_sentry_no_dsn_skips(self):
        import observability.sentry as mod

        mod.setup_sentry("svc")
        assert not mod._initialized

    @patch.dict(os.environ, {"SENTRY_DSN": "https://key@sentry.io/1"})
    def test_setup_sentry_initializes(self):
        mock_sdk = MagicMock()
        mock_fast = MagicMock()
        mock_celery = MagicMock()
        mock_logging = MagicMock()
        with patch.dict(
            "sys.modules",
            {
                "sentry_sdk": mock_sdk,
                "sentry_sdk.integrations": MagicMock(),
                "sentry_sdk.integrations.fastapi": mock_fast,
                "sentry_sdk.integrations.celery": mock_celery,
                "sentry_sdk.integrations.logging": mock_logging,
            },
        ):
            mock_fast.FastApiIntegration = MagicMock(return_value="fast_int")
            mock_celery.CeleryIntegration = MagicMock(return_value="celery_int")
            mock_logging.LoggingIntegration = MagicMock(return_value="log_int")
            import observability.sentry as mod

            mod._initialized = False
            mod.setup_sentry("svc")
            mock_sdk.init.assert_called_once()

    @patch(
        "observability.sentry.get_context_dict", return_value={"user_id": "u1", "user_email": "a@b.com", "org_id": None}
    )
    def test_set_sentry_context_sets_tags(self, _):
        mock_sdk = MagicMock()
        mock_scope = MagicMock()
        mock_sdk.get_current_scope.return_value = mock_scope
        with patch.dict("sys.modules", {"sentry_sdk": mock_sdk}):
            from observability.sentry import set_sentry_context

            set_sentry_context()
        mock_scope.set_tag.assert_any_call("ct.user_id", "u1")
        mock_scope.set_user.assert_called_once_with({"id": "u1", "email": "a@b.com"})

    @patch("observability.sentry.set_sentry_context")
    def test_capture_exception_with_context(self, mock_set_ctx):
        mock_sdk = MagicMock()
        with patch.dict("sys.modules", {"sentry_sdk": mock_sdk}):
            from observability.sentry import capture_exception_with_context

            err = ValueError("boom")
            capture_exception_with_context(err, extra={"key": "val"})
        mock_sdk.capture_exception.assert_called_once_with(err)
        mock_sdk.get_isolation_scope().set_extra.assert_called_once_with("key", "val")


# ---------------------------------------------------------------------------
# posthog.py
# ---------------------------------------------------------------------------


class TestPosthog:
    def setup_method(self):
        get_settings.cache_clear()
        import observability.posthog as mod

        mod._initialized = False
        mod._client = None

    def teardown_method(self):
        get_settings.cache_clear()

    @patch.dict(os.environ, {"POSTHOG_ENABLED": "false"})
    def test_setup_posthog_disabled(self):
        import observability.posthog as mod

        mod.setup_posthog()
        assert mod._client is None
        assert mod._initialized is True

    @patch.dict(os.environ, {"POSTHOG_ENABLED": "true", "POSTHOG_API_KEY": ""}, clear=False)
    def test_setup_posthog_no_key(self):
        import observability.posthog as mod

        mod.setup_posthog()
        assert mod._client is None

    @patch.dict(
        os.environ, {"POSTHOG_ENABLED": "true", "POSTHOG_API_KEY": "phc_test", "POSTHOG_HOST": "https://ph.example.com"}
    )
    def test_setup_posthog_success(self):
        mock_ph_mod = MagicMock()
        mock_client = MagicMock()
        mock_ph_mod.Posthog.return_value = mock_client
        with patch.dict("sys.modules", {"posthog": mock_ph_mod}):
            import observability.posthog as mod

            mod._initialized = False
            mod._client = None
            mod.setup_posthog()
        mock_ph_mod.Posthog.assert_called_once_with("phc_test", host="https://ph.example.com")
        assert mod._client is mock_client

    @patch("observability.posthog.get_context_dict", return_value={"user_id": "u1", "request_id": "r1"})
    def test_track_event_sends(self, _):
        import observability.posthog as mod

        mock_client = MagicMock()
        mod._client = mock_client
        mod.track_event("job.submitted", {"key": "val"})
        mock_client.capture.assert_called_once_with(
            distinct_id="u1",
            event="job.submitted",
            properties=ANY,
            groups=None,
        )

    def test_track_event_noop_when_no_client(self):
        import observability.posthog as mod

        mod._client = None
        mod.track_event("job.submitted")  # should not raise

    def test_shutdown_posthog(self):
        import observability.posthog as mod

        mock_client = MagicMock()
        mod._client = mock_client
        mod.shutdown_posthog()
        mock_client.shutdown.assert_called_once()


# ---------------------------------------------------------------------------
# ai_observability.py
# ---------------------------------------------------------------------------


class TestAIObservability:
    @patch("observability.ai_observability.track_event")
    @patch("observability.ai_observability._get_tracer", return_value=None)
    def test_tracker_context_manager_completes(self, _tracer, mock_event):
        from observability.ai_observability import AIWorkflowTracker

        with AIWorkflowTracker("caa", job_id="j1") as t:
            t.record_tokens(input_tokens=100, output_tokens=50, cost_usd=0.01)
        assert t.status == "completed"
        assert t.input_tokens == 100
        assert t.output_tokens == 50
        assert t.total_cost_usd == pytest.approx(0.01)
        assert mock_event.call_count == 2  # started + completed

    @patch("observability.ai_observability.track_event")
    @patch("observability.ai_observability._get_tracer", return_value=None)
    def test_tracker_records_failure_on_exception(self, _tracer, mock_event):
        from observability.ai_observability import AIWorkflowTracker

        with pytest.raises(RuntimeError):
            with AIWorkflowTracker("taa", job_id="j2") as t:
                raise RuntimeError("agent error")
        assert t.status == "failed"

    @patch("observability.ai_observability.track_event")
    @patch("observability.ai_observability._get_tracer")
    def test_tracker_creates_span_when_tracer_available(self, mock_get_tracer, _):
        mock_tracer = MagicMock()
        mock_span = MagicMock()
        mock_tracer.start_span.return_value = mock_span
        mock_get_tracer.return_value = mock_tracer
        from observability.ai_observability import AIWorkflowTracker

        with AIWorkflowTracker("pea", job_id="j3", model="gpt-4"):
            pass
        mock_tracer.start_span.assert_called_once()
        mock_span.set_attribute.assert_any_call("ai.status", "completed")
        mock_span.end.assert_called_once()

    @patch("observability.ai_observability.track_event")
    @patch("observability.ai_observability._get_tracer", return_value=None)
    def test_track_ai_workflow_decorator(self, _tracer, mock_event):
        from observability.ai_observability import track_ai_workflow

        @track_ai_workflow("dec_agent", model="claude")
        def my_func(job_id="x"):
            return 42

        result = my_func(job_id="j4")
        assert result == 42
        assert mock_event.call_count == 2


class TestStructuredLogging:
    def test_aiokafka_logger_capped_at_warning(self):
        """setup_logging() must cap aiokafka at WARNING so its ERROR-level
        broker-unreachable messages don't reach Sentry (CT-DEV-7F / CT-DEV-7G)."""
        import logging

        import observability.structured_logging as sl

        orig = sl._initialized
        sl._initialized = False
        try:
            with patch("observability.structured_logging.get_settings") as mock_cfg:
                cfg = MagicMock()
                cfg.LOG_FORMAT = "text"
                cfg.LOG_LEVEL = "INFO"
                mock_cfg.return_value = cfg
                sl.setup_logging()
        finally:
            sl._initialized = orig

        assert logging.getLogger("aiokafka").level <= logging.WARNING
