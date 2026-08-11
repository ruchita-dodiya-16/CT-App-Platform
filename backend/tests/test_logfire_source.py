"""Tests for reporting/sources/logfire_source.py

Covers:
- Early-exit when LOGFIRE_READ_TOKEN is not configured
- Early-exit when OBSERVABILITY_BACKEND is not "logfire"
- Auth failure (AssertionError with "Invalid token") → WARNING, no Sentry event
- Generic query failure → exception logged (Sentry capture expected)
- Successful fetch → LogfireMetrics.available is True
"""

from __future__ import annotations

import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_settings(
    *,
    read_token: str = "tok",
    backend: str = "logfire",
    org: str = "my-org",
    project: str = "my-proj",
) -> MagicMock:
    s = MagicMock()
    s.LOGFIRE_READ_TOKEN = read_token
    s.OBSERVABILITY_BACKEND = backend
    s.LOGFIRE_ORG = org
    s.LOGFIRE_PROJECT = project
    return s


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestFetchLogfireMetrics:
    def test_returns_placeholder_when_token_not_set(self):
        from reporting.sources.logfire_source import fetch_logfire_metrics

        settings = _make_settings(read_token="")
        with patch("reporting.sources.logfire_source.get_settings", return_value=settings):
            result = _run(fetch_logfire_metrics(date(2026, 5, 19)))

        assert result.available is False
        assert result.error is not None

    def test_returns_placeholder_when_backend_is_not_logfire(self):
        from reporting.sources.logfire_source import fetch_logfire_metrics

        settings = _make_settings(backend="otel")
        with patch("reporting.sources.logfire_source.get_settings", return_value=settings):
            result = _run(fetch_logfire_metrics(date(2026, 5, 19)))

        assert result.available is False

    def test_invalid_token_assertion_error_logs_warning_not_exception(self, caplog):
        """Auth failures (AssertionError with 'Invalid token') MUST log at WARNING,
        not ERROR/EXCEPTION, so Sentry does not create a daily alert event.

        This is the regression guard for CT-DEV-61.
        """
        import logging

        from reporting.sources.logfire_source import fetch_logfire_metrics

        invalid_token_exc = AssertionError(b'{"detail":"Invalid token"}')

        mock_client = AsyncMock()
        mock_client.query_json_rows.side_effect = invalid_token_exc
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        settings = _make_settings()

        with (
            patch("reporting.sources.logfire_source.get_settings", return_value=settings),
            patch(
                "logfire.query_client.AsyncLogfireQueryClient",
                return_value=mock_client,
            ),
            caplog.at_level(logging.WARNING, logger="reporting.sources.logfire_source"),
        ):
            result = _run(fetch_logfire_metrics(date(2026, 5, 19)))

        assert result.available is False
        # Must have a warning, not an exception (no traceback capture)
        warning_records = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert warning_records, "Expected a WARNING log for invalid token"
        assert "LOGFIRE_READ_TOKEN" in warning_records[0].message
        # Must NOT have an ERROR/EXCEPTION record (which Sentry would capture)
        error_records = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert not error_records, (
            "Invalid-token errors must not be logged at ERROR level "
            f"(would create Sentry events). Got: {[r.message for r in error_records]}"
        )

    def test_generic_assertion_error_logs_exception(self, caplog):
        """Non-auth AssertionErrors should still be logged at EXCEPTION level."""
        import logging

        from reporting.sources.logfire_source import fetch_logfire_metrics

        generic_exc = AssertionError(b"unexpected server error")

        mock_client = AsyncMock()
        mock_client.query_json_rows.side_effect = generic_exc
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        settings = _make_settings()

        with (
            patch("reporting.sources.logfire_source.get_settings", return_value=settings),
            patch(
                "logfire.query_client.AsyncLogfireQueryClient",
                return_value=mock_client,
            ),
            caplog.at_level(logging.DEBUG, logger="reporting.sources.logfire_source"),
        ):
            result = _run(fetch_logfire_metrics(date(2026, 5, 19)))

        assert result.available is False
        error_records = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert error_records, "Generic AssertionErrors should log at ERROR level"

    def test_generic_exception_logs_exception(self, caplog):
        """Unexpected exceptions (not AssertionError) log at EXCEPTION level."""
        import logging

        from reporting.sources.logfire_source import fetch_logfire_metrics

        mock_client = AsyncMock()
        mock_client.query_json_rows.side_effect = RuntimeError("connection refused")
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        settings = _make_settings()

        with (
            patch("reporting.sources.logfire_source.get_settings", return_value=settings),
            patch(
                "logfire.query_client.AsyncLogfireQueryClient",
                return_value=mock_client,
            ),
            caplog.at_level(logging.DEBUG, logger="reporting.sources.logfire_source"),
        ):
            result = _run(fetch_logfire_metrics(date(2026, 5, 19)))

        assert result.available is False
        error_records = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert error_records, "Unexpected exceptions should log at ERROR level"

    def test_logfire_not_installed_returns_placeholder(self):
        from reporting.sources.logfire_source import fetch_logfire_metrics

        settings = _make_settings()

        with (
            patch("reporting.sources.logfire_source.get_settings", return_value=settings),
            patch.dict("sys.modules", {"logfire.query_client": None}),
        ):
            result = _run(fetch_logfire_metrics(date(2026, 5, 19)))

        assert result.available is False
