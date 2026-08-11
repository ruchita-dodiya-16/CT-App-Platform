"""
Tests for environment-scoped reporting.

Verifies that:
  1. sentry_source  — Sentry API URL contains &environment=<SENTRY_ENVIRONMENT>
  2. posthog_source — HogQL queries contain AND properties['$host'] = '<host>'
  3. email subject  — includes [ENVIRONMENT] label
  4. templates      — rendered HTML/text contain environment name and host
  5. DigestPayload  — carries environment + app_host fields
  6. Celery task    — task execution returns correct payload shape with env data
  7. No cross-contamination — demo env never queries prod host and vice-versa
"""

from __future__ import annotations

import asyncio
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── helpers ──────────────────────────────────────────────────────────────────


def _make_settings(env: str, frontend_url: str) -> MagicMock:
    s = MagicMock()
    s.SENTRY_ENVIRONMENT = env
    s.FRONTEND_URL = frontend_url
    s.SENTRY_API_TOKEN = "tok"
    s.SENTRY_ORG_SLUG = "cognitivtrust"
    s.SENTRY_PROJECT_SLUGS = "ct-dev"
    s.POSTHOG_PERSONAL_API_KEY = "phx_test"
    s.POSTHOG_PROJECT_ID = "349914"
    s.DAILY_DIGEST_RECIPIENTS = "test@example.com"
    s.LOGFIRE_TOKEN = None
    s.LOGFIRE_READ_TOKEN = None
    s.OBSERVABILITY_BACKEND = "none"
    return s


DEMO_SETTINGS = _make_settings("demo", "https://dev-app.cognitivtrust.com")
PROD_SETTINGS = _make_settings("production", "https://app.cognitivtrust.com")


# ── 1. Sentry source — environment query param ───────────────────────────────


class TestSentrySourceEnvFilter:
    """Sentry API requests must include &environment=<SENTRY_ENVIRONMENT>."""

    def _run(self, settings):
        captured_urls: list[str] = []

        async def fake_get(client, url):
            captured_urls.append(url)
            return []

        with (
            patch("reporting.sources.sentry_source.get_settings", return_value=settings),
            patch("reporting.sources.sentry_source._get", side_effect=fake_get),
        ):
            asyncio.get_event_loop().run_until_complete(
                __import__(
                    "reporting.sources.sentry_source",
                    fromlist=["fetch_sentry_metrics"],
                ).fetch_sentry_metrics(date(2026, 5, 11))
            )
        return captured_urls

    def test_demo_url_contains_demo_environment(self):
        urls = self._run(DEMO_SETTINGS)
        assert urls, "no Sentry API calls were made"
        assert all("environment=demo" in u for u in urls), f"expected 'environment=demo' in all URLs, got: {urls}"

    def test_prod_url_contains_production_environment(self):
        urls = self._run(PROD_SETTINGS)
        assert urls, "no Sentry API calls were made"
        assert all("environment=production" in u for u in urls), (
            f"expected 'environment=production' in all URLs, got: {urls}"
        )

    def test_demo_never_queries_production_environment(self):
        urls = self._run(DEMO_SETTINGS)
        assert not any("environment=production" in u for u in urls)

    def test_prod_never_queries_demo_environment(self):
        urls = self._run(PROD_SETTINGS)
        assert not any("environment=demo" in u for u in urls)


# ── 2. PostHog source — $host filter ────────────────────────────────────────


class TestPostHogSourceHostFilter:
    """HogQL queries must include AND properties['$host'] = '<derived-host>'."""

    def _run(self, settings):
        captured_queries: list[str] = []

        async def fake_hogql(client, project_id, query):
            captured_queries.append(query)
            return []

        with (
            patch("reporting.sources.posthog_source.get_settings", return_value=settings),
            patch("reporting.sources.posthog_source._hogql", side_effect=fake_hogql),
        ):
            asyncio.get_event_loop().run_until_complete(
                __import__(
                    "reporting.sources.posthog_source",
                    fromlist=["fetch_posthog_metrics"],
                ).fetch_posthog_metrics(date(2026, 5, 11))
            )
        return captured_queries

    def test_demo_queries_filter_by_dev_host(self):
        queries = self._run(DEMO_SETTINGS)
        assert queries, "no PostHog HogQL calls were made"
        assert all("dev-app.cognitivtrust.com" in q for q in queries), (
            "expected dev-app host in all queries, got:\n" + "\n".join(queries)
        )

    def test_prod_queries_filter_by_prod_host(self):
        queries = self._run(PROD_SETTINGS)
        assert queries, "no PostHog HogQL calls were made"
        assert all("app.cognitivtrust.com" in q for q in queries), (
            "expected prod host in all queries, got:\n" + "\n".join(queries)
        )

    def test_demo_never_queries_prod_host(self):
        queries = self._run(DEMO_SETTINGS)
        # dev-app contains "app" so check exact host prefix
        assert not any("'app.cognitivtrust.com'" in q for q in queries), "demo should not query prod host"

    def test_prod_never_queries_dev_host(self):
        queries = self._run(PROD_SETTINGS)
        assert not any("dev-app.cognitivtrust.com" in q for q in queries), "prod should not query dev host"

    def test_all_query_types_have_host_filter(self):
        """Sessions, pageview count, top pages, geo and session IDs all filtered."""
        queries = self._run(PROD_SETTINGS)
        # There should be 5 distinct HogQL calls per run
        assert len(queries) == 5, f"expected 5 HogQL calls, got {len(queries)}"
        for q in queries:
            assert "app.cognitivtrust.com" in q, f"query missing host filter:\n{q}"


# ── 3. Email subject includes environment label ───────────────────────────────


class TestEmailSubject:
    def _captured_subject(self, env: str) -> str:
        from reporting.daily_digest import DigestPayload
        from reporting.sources.db_source import DbMetrics
        from reporting.sources.logfire_source import LogfireMetrics
        from reporting.sources.posthog_source import PostHogMetrics
        from reporting.sources.sentry_source import SentryMetrics

        payload = DigestPayload(
            report_date=date(2026, 5, 11),
            sentry=SentryMetrics(report_date=date(2026, 5, 11)),
            posthog=PostHogMetrics(report_date=date(2026, 5, 11)),
            db=DbMetrics(report_date=date(2026, 5, 11)),
            logfire=LogfireMetrics(report_date=date(2026, 5, 11)),
            environment=env,
            app_host="app.cognitivtrust.com",
        )

        captured: list[dict] = []

        def fake_send(subject, recipients, html, text):
            captured.append({"subject": subject})

        settings = _make_settings(env, "https://app.cognitivtrust.com")
        with (
            patch("reporting.email.get_settings", return_value=settings),
            patch("reporting.email.send_email", side_effect=fake_send),
        ):
            from reporting.email import render_and_send

            render_and_send(payload)

        assert captured, "send_email was never called"
        return captured[0]["subject"]

    def test_production_subject_contains_production(self):
        subject = self._captured_subject("production")
        assert "[PRODUCTION]" in subject, f"subject was: {subject}"

    def test_demo_subject_contains_demo(self):
        subject = self._captured_subject("demo")
        assert "[DEMO]" in subject, f"subject was: {subject}"

    def test_subject_contains_report_date(self):
        subject = self._captured_subject("production")
        assert "2026-05-11" in subject, f"subject was: {subject}"


# ── 4. Templates render environment badge ───────────────────────────────────


class TestTemplateRendering:
    def _make_payload(self, env: str, host: str):
        from reporting.daily_digest import DigestPayload
        from reporting.sources.db_source import DbMetrics
        from reporting.sources.logfire_source import LogfireMetrics
        from reporting.sources.posthog_source import PostHogMetrics
        from reporting.sources.sentry_source import SentryMetrics

        return DigestPayload(
            report_date=date(2026, 5, 11),
            sentry=SentryMetrics(report_date=date(2026, 5, 11)),
            posthog=PostHogMetrics(report_date=date(2026, 5, 11)),
            db=DbMetrics(report_date=date(2026, 5, 11)),
            logfire=LogfireMetrics(report_date=date(2026, 5, 11)),
            environment=env,
            app_host=host,
        )

    def _render(self, template_name: str, payload) -> str:
        from pathlib import Path

        from jinja2 import Environment, FileSystemLoader, select_autoescape

        templates_dir = Path(__file__).parent.parent / "reporting" / "templates"
        jenv = Environment(
            loader=FileSystemLoader(str(templates_dir)),
            autoescape=select_autoescape(["html", "j2"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        return jenv.get_template(template_name).render(payload=payload)

    def test_html_header_shows_production_badge(self):
        payload = self._make_payload("production", "app.cognitivtrust.com")
        html = self._render("daily_digest.html.j2", payload)
        assert "PRODUCTION" in html
        assert "app.cognitivtrust.com" in html

    def test_html_header_shows_demo_badge(self):
        payload = self._make_payload("demo", "dev-app.cognitivtrust.com")
        html = self._render("daily_digest.html.j2", payload)
        assert "DEMO" in html
        assert "dev-app.cognitivtrust.com" in html

    def test_html_footer_shows_environment(self):
        payload = self._make_payload("production", "app.cognitivtrust.com")
        html = self._render("daily_digest.html.j2", payload)
        assert "PRODUCTION" in html

    def test_txt_header_shows_environment(self):
        payload = self._make_payload("production", "app.cognitivtrust.com")
        txt = self._render("daily_digest.txt.j2", payload)
        assert "[PRODUCTION]" in txt
        assert "app.cognitivtrust.com" in txt

    def test_txt_footer_shows_environment(self):
        payload = self._make_payload("demo", "dev-app.cognitivtrust.com")
        txt = self._render("daily_digest.txt.j2", payload)
        assert "DEMO" in txt


# ── 5. DigestPayload carries env fields ──────────────────────────────────────


class TestDigestPayloadFields:
    def test_payload_has_environment_field(self):
        from reporting.daily_digest import DigestPayload
        from reporting.sources.db_source import DbMetrics
        from reporting.sources.logfire_source import LogfireMetrics
        from reporting.sources.posthog_source import PostHogMetrics
        from reporting.sources.sentry_source import SentryMetrics

        p = DigestPayload(
            report_date=date(2026, 5, 11),
            sentry=SentryMetrics(report_date=date(2026, 5, 11)),
            posthog=PostHogMetrics(report_date=date(2026, 5, 11)),
            db=DbMetrics(report_date=date(2026, 5, 11)),
            logfire=LogfireMetrics(report_date=date(2026, 5, 11)),
            environment="production",
            app_host="app.cognitivtrust.com",
        )
        assert p.environment == "production"
        assert p.app_host == "app.cognitivtrust.com"

    def test_payload_default_environment_is_production(self):
        from reporting.daily_digest import DigestPayload
        from reporting.sources.db_source import DbMetrics
        from reporting.sources.logfire_source import LogfireMetrics
        from reporting.sources.posthog_source import PostHogMetrics
        from reporting.sources.sentry_source import SentryMetrics

        p = DigestPayload(
            report_date=date(2026, 5, 11),
            sentry=SentryMetrics(report_date=date(2026, 5, 11)),
            posthog=PostHogMetrics(report_date=date(2026, 5, 11)),
            db=DbMetrics(report_date=date(2026, 5, 11)),
            logfire=LogfireMetrics(report_date=date(2026, 5, 11)),
        )
        assert p.environment == "production"


# ── 6. run_daily_digest end-to-end (simulates Celery worker execution) ───────


class TestRunDailyDigestEndToEnd:
    """
    Runs run_daily_digest() with all external calls mocked.
    Verifies that env/host are threaded through the payload and that
    render_and_send receives a payload with correct environment details.
    """

    def _run(self, settings_mock):
        from reporting.sources.db_source import DbMetrics
        from reporting.sources.logfire_source import LogfireMetrics
        from reporting.sources.posthog_source import PostHogMetrics
        from reporting.sources.sentry_source import SentryMetrics

        mock_sentry = SentryMetrics(report_date=date(2026, 5, 11), total_errors=3, new_issues=2)
        mock_posthog = PostHogMetrics(report_date=date(2026, 5, 11), unique_users=42, total_sessions=55)
        mock_db = DbMetrics(report_date=date(2026, 5, 11), new_users=5, new_orgs=1, total_users=100)
        mock_logfire = LogfireMetrics(report_date=date(2026, 5, 11), available=False)

        captured_payload: list = []

        def fake_render_and_send(payload):
            captured_payload.append(payload)
            return "<html/>", "text"

        with (
            patch("reporting.daily_digest.get_settings", return_value=settings_mock),
            patch("reporting.daily_digest.fetch_sentry_metrics", new=AsyncMock(return_value=mock_sentry)),
            patch("reporting.daily_digest.fetch_posthog_metrics", new=AsyncMock(return_value=mock_posthog)),
            patch("reporting.daily_digest.fetch_db_metrics", new=AsyncMock(return_value=mock_db)),
            patch("reporting.daily_digest.fetch_logfire_metrics", new=AsyncMock(return_value=mock_logfire)),
            patch("reporting.daily_digest.render_and_send", side_effect=fake_render_and_send),
            patch("reporting.daily_digest.persist_report", new=AsyncMock()),
        ):
            from reporting.daily_digest import run_daily_digest

            payload = asyncio.get_event_loop().run_until_complete(run_daily_digest(date(2026, 5, 11)))

        return payload, captured_payload

    def test_demo_payload_has_demo_environment(self):
        payload, sent = self._run(DEMO_SETTINGS)
        assert payload.environment == "demo"
        assert sent[0].environment == "demo"

    def test_demo_payload_has_dev_host(self):
        payload, sent = self._run(DEMO_SETTINGS)
        assert payload.app_host == "dev-app.cognitivtrust.com"
        assert sent[0].app_host == "dev-app.cognitivtrust.com"

    def test_prod_payload_has_production_environment(self):
        payload, sent = self._run(PROD_SETTINGS)
        assert payload.environment == "production"
        assert sent[0].environment == "production"

    def test_prod_payload_has_prod_host(self):
        payload, sent = self._run(PROD_SETTINGS)
        assert payload.app_host == "app.cognitivtrust.com"
        assert sent[0].app_host == "app.cognitivtrust.com"

    def test_sentry_metrics_propagated(self):
        payload, _ = self._run(PROD_SETTINGS)
        assert payload.sentry.total_errors == 3
        assert payload.sentry.new_issues == 2

    def test_posthog_metrics_propagated(self):
        payload, _ = self._run(DEMO_SETTINGS)
        assert payload.posthog.unique_users == 42
        assert payload.posthog.total_sessions == 55

    def test_run_daily_digest_defaults_to_yesterday_when_no_date(self):
        """daily_digest.py line 75 — report_date=None uses yesterday."""
        from datetime import timedelta

        with (
            patch("reporting.daily_digest.get_settings", return_value=PROD_SETTINGS),
            patch(
                "reporting.daily_digest.fetch_sentry_metrics",
                new=AsyncMock(return_value=MagicMock(total_errors=0, new_issues=0, top_issues=[])),
            ),
            patch(
                "reporting.daily_digest.fetch_posthog_metrics",
                new=AsyncMock(return_value=MagicMock(unique_users=0, total_sessions=0, session_ids=[])),
            ),
            patch(
                "reporting.daily_digest.fetch_db_metrics",
                new=AsyncMock(return_value=MagicMock(new_users=0, new_orgs=0, total_users=0)),
            ),
            patch(
                "reporting.daily_digest.fetch_logfire_metrics", new=AsyncMock(return_value=MagicMock(available=False))
            ),
            patch("reporting.daily_digest.render_and_send", return_value=("<html/>", "txt")),
            patch("reporting.daily_digest.persist_report", new=AsyncMock()),
        ):
            from reporting.daily_digest import run_daily_digest

            payload = asyncio.get_event_loop().run_until_complete(
                run_daily_digest(None)  # no date → uses yesterday
            )
        assert payload.report_date == date.today() - timedelta(days=1)


# ── 7. email.py — no-recipients path (lines 44-45) ───────────────────────────


class TestEmailNoRecipients:
    def test_no_recipients_returns_html_text_without_sending(self):
        """email.py lines 44-45 — returns early when DAILY_DIGEST_RECIPIENTS empty."""
        from reporting.daily_digest import DigestPayload
        from reporting.email import render_and_send
        from reporting.sources.db_source import DbMetrics
        from reporting.sources.logfire_source import LogfireMetrics
        from reporting.sources.posthog_source import PostHogMetrics
        from reporting.sources.sentry_source import SentryMetrics

        payload = DigestPayload(
            report_date=date(2026, 5, 11),
            sentry=SentryMetrics(report_date=date(2026, 5, 11)),
            posthog=PostHogMetrics(report_date=date(2026, 5, 11)),
            db=DbMetrics(report_date=date(2026, 5, 11)),
            logfire=LogfireMetrics(report_date=date(2026, 5, 11)),
            environment="production",
        )

        empty_settings = _make_settings("production", "https://app.cognitivtrust.com")
        empty_settings.DAILY_DIGEST_RECIPIENTS = ""

        send_mock = MagicMock()
        with (
            patch("reporting.email.get_settings", return_value=empty_settings),
            patch("reporting.email.send_email", side_effect=send_mock),
            patch("os.getenv", return_value=""),
        ):
            html, text = render_and_send(payload)

        send_mock.assert_not_called()
        assert html  # rendered template still returned
        assert text


# ── 8. sentry_source.py — uncovered branches ─────────────────────────────────


class TestSentrySourceBranches:
    def test_not_configured_returns_error_metrics(self):
        """sentry_source.py lines 73-74 — missing config returns error payload."""
        import asyncio

        from reporting.sources.sentry_source import fetch_sentry_metrics

        no_creds = _make_settings("production", "https://app.cognitivtrust.com")
        no_creds.SENTRY_API_TOKEN = ""  # empty → triggers early return

        with patch("reporting.sources.sentry_source.get_settings", return_value=no_creds):
            result = asyncio.get_event_loop().run_until_complete(fetch_sentry_metrics(date(2026, 5, 11)))

        assert result.error is not None
        assert "Not configured" in result.error
        assert result.total_errors == 0

    def test_issues_parsed_with_tags_and_counts(self):
        """sentry_source.py lines 102-106 — issue data processed, tags extracted."""
        import asyncio

        from reporting.sources.sentry_source import fetch_sentry_metrics

        fake_issues = [
            {
                "id": "101",
                "title": "ValueError in /api/v1/...",
                "culprit": "api.v1.routes",
                "level": "error",
                "count": "7",
                "tags": [
                    {"key": "ct.trace_id", "value": "abc123"},
                    {"key": "ct.session_id", "value": "sess-xyz"},
                ],
            },
            {
                "id": "102",
                "title": "KeyError in worker",
                "culprit": "tasks.worker",
                "level": "warning",
                "count": "2",
                "tags": [],
            },
        ]

        async def fake_get(client, url):
            return fake_issues

        with (
            patch("reporting.sources.sentry_source.get_settings", return_value=PROD_SETTINGS),
            patch("reporting.sources.sentry_source._get", side_effect=fake_get),
        ):
            result = asyncio.get_event_loop().run_until_complete(fetch_sentry_metrics(date(2026, 5, 11)))

        assert result.total_errors == 9  # 7 + 2
        assert result.new_issues == 2
        assert result.top_issues[0].trace_id == "abc123"
        assert result.top_issues[0].session_id == "sess-xyz"
        assert result.top_issues[1].trace_id is None

    def test_exception_returns_error_metrics(self):
        """sentry_source.py lines 127-129 — network failure returns error payload."""
        import asyncio

        from reporting.sources.sentry_source import fetch_sentry_metrics

        async def boom(client, url):
            raise RuntimeError("connection refused")

        with (
            patch("reporting.sources.sentry_source.get_settings", return_value=PROD_SETTINGS),
            patch("reporting.sources.sentry_source._get", side_effect=boom),
        ):
            result = asyncio.get_event_loop().run_until_complete(fetch_sentry_metrics(date(2026, 5, 11)))

        assert result.error is not None
        assert "connection refused" in result.error

    def test_get_function_calls_client_and_returns_json(self):
        """sentry_source.py lines 60-62 — _get() raises_for_status + returns json."""
        import asyncio

        from reporting.sources.sentry_source import _get

        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = [{"id": "1"}]

        mock_client = MagicMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        result = asyncio.get_event_loop().run_until_complete(_get(mock_client, "https://sentry.io/api/0/test/"))

        mock_resp.raise_for_status.assert_called_once()
        assert result == [{"id": "1"}]


# ── 9. posthog_source.py — uncovered branches ────────────────────────────────


class TestPostHogSourceBranches:
    def test_not_configured_returns_error_metrics(self):
        """posthog_source.py lines 79-80 — missing config returns error payload."""
        import asyncio

        from reporting.sources.posthog_source import fetch_posthog_metrics

        no_creds = _make_settings("production", "https://app.cognitivtrust.com")
        no_creds.POSTHOG_PERSONAL_API_KEY = None
        no_creds.POSTHOG_PROJECT_ID = None

        with patch("reporting.sources.posthog_source.get_settings", return_value=no_creds):
            result = asyncio.get_event_loop().run_until_complete(fetch_posthog_metrics(date(2026, 5, 11)))

        assert result.error is not None
        assert "Not configured" in result.error

    def test_sessions_rows_parsed_when_non_empty(self):
        """posthog_source.py lines 122-123 — sessions_rows has data → users/sessions set."""
        import asyncio

        from reporting.sources.posthog_source import fetch_posthog_metrics

        call_count = {"n": 0}

        async def fake_hogql(client, project_id, query):
            n = call_count["n"]
            call_count["n"] += 1
            if n == 0:  # sessions/users query
                return [[12, 8]]  # 12 sessions, 8 users
            return []

        with (
            patch("reporting.sources.posthog_source.get_settings", return_value=PROD_SETTINGS),
            patch("reporting.sources.posthog_source._hogql", side_effect=fake_hogql),
        ):
            result = asyncio.get_event_loop().run_until_complete(fetch_posthog_metrics(date(2026, 5, 11)))

        assert result.total_sessions == 12
        assert result.unique_users == 8

    def test_exception_returns_error_metrics(self):
        """posthog_source.py lines 188-190 — HogQL failure returns error payload."""
        import asyncio

        from reporting.sources.posthog_source import fetch_posthog_metrics

        async def boom(client, project_id, query):
            raise RuntimeError("api timeout")

        with (
            patch("reporting.sources.posthog_source.get_settings", return_value=PROD_SETTINGS),
            patch("reporting.sources.posthog_source._hogql", side_effect=boom),
        ):
            result = asyncio.get_event_loop().run_until_complete(fetch_posthog_metrics(date(2026, 5, 11)))

        assert result.error is not None
        assert "api timeout" in result.error

    def test_hogql_function_posts_and_returns_results(self):
        """posthog_source.py lines 65-70 — _hogql() posts, raises, returns results."""
        import asyncio

        from reporting.sources.posthog_source import _hogql

        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {"results": [[1, 2], [3, 4]]}

        mock_client = MagicMock()
        mock_client.post = AsyncMock(return_value=mock_resp)

        result = asyncio.get_event_loop().run_until_complete(_hogql(mock_client, "proj123", "SELECT 1"))

        mock_resp.raise_for_status.assert_called_once()
        assert result == [[1, 2], [3, 4]]

    def test_hogql_returns_empty_list_when_no_results_key(self):
        """posthog_source.py line 70 — missing results key returns []."""
        import asyncio

        from reporting.sources.posthog_source import _hogql

        mock_resp = MagicMock()
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {}  # no "results" key

        mock_client = MagicMock()
        mock_client.post = AsyncMock(return_value=mock_resp)

        result = asyncio.get_event_loop().run_until_complete(_hogql(mock_client, "proj123", "SELECT 1"))

        assert result == []


# ── 10. observability/posthog.py — uncovered branches ───────────────────────


class TestPostHogObservabilityBranches:
    """Covers the branches in observability/posthog.py missed by test_observability.py."""

    def _reset_posthog_module(self):
        """Force-reset module globals so each test starts from a clean state."""
        import observability.posthog as ph

        ph._client = None
        ph._initialized = False

    def test_setup_posthog_idempotent_already_initialized(self):
        """posthog.py line 28 — second call returns immediately."""
        import observability.posthog as ph

        self._reset_posthog_module()
        ph._initialized = True  # pretend already set up

        with patch("observability.posthog.get_settings") as mock_settings:
            from observability.posthog import setup_posthog

            setup_posthog()  # should return immediately, never touching get_settings
            mock_settings.assert_not_called()

    def test_setup_posthog_import_error(self):
        """posthog.py lines 49-51 — posthog package missing → disabled gracefully."""
        import sys

        import observability.posthog as ph

        self._reset_posthog_module()

        settings = _make_settings("production", "https://app.cognitivtrust.com")
        settings.POSTHOG_ENABLED = True
        settings.POSTHOG_API_KEY = "phx_test"
        settings.POSTHOG_HOST = "https://app.posthog.com"

        # Setting a module entry to None in sys.modules causes Python to raise
        # ImportError when code tries `from posthog import Posthog`.
        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch.dict(sys.modules, {"posthog": None}),
        ):
            ph.setup_posthog()  # should not raise

        assert ph._initialized is True
        assert ph._client is None

    def test_setup_posthog_generic_exception(self):
        """posthog.py lines 52-54 — Posthog() constructor raises → disabled."""
        import sys

        import observability.posthog as ph

        self._reset_posthog_module()

        settings = _make_settings("production", "https://app.cognitivtrust.com")
        settings.POSTHOG_ENABLED = True
        settings.POSTHOG_API_KEY = "phx_test"
        settings.POSTHOG_HOST = "https://app.posthog.com"

        exploding_posthog = MagicMock()
        exploding_posthog.Posthog.side_effect = RuntimeError("server unreachable")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch.dict(sys.modules, {"posthog": exploding_posthog}),
        ):
            ph.setup_posthog()  # should not raise

        assert ph._initialized is True
        assert ph._client is None

    def test_track_event_includes_session_id(self):
        """posthog.py line 115 — session_id in context → $session_id added to props."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch(
                "observability.posthog.get_context_dict",
                return_value={
                    "user_id": "u1",
                    "session_id": "sess-abc",
                },
            ),
        ):
            from observability.posthog import track_event

            track_event("test.event")

        call_kwargs = mock_client.capture.call_args[1]
        assert call_kwargs["properties"]["$session_id"] == "sess-abc"

    def test_track_event_includes_request_id(self):
        """posthog.py line 119 — request_id in context → ct.request_id added."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch(
                "observability.posthog.get_context_dict",
                return_value={
                    "user_id": "u1",
                    "request_id": "req-999",
                },
            ),
        ):
            from observability.posthog import track_event

            track_event("test.event")

        call_kwargs = mock_client.capture.call_args[1]
        assert call_kwargs["properties"]["ct.request_id"] == "req-999"

    def test_track_event_otel_exception_swallowed(self):
        """posthog.py lines 130-131 — OTEL call raises → exception swallowed silently."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch("observability.posthog.get_context_dict", return_value={"user_id": "u1"}),
            patch("opentelemetry.trace.get_current_span", side_effect=RuntimeError("otel broken")),
        ):
            from observability.posthog import track_event

            track_event("test.event")  # must not raise

        # Event is still captured despite OTEL failure
        mock_client.capture.assert_called_once()

    def test_track_event_includes_otel_trace_id(self):
        """posthog.py lines 129-131 — valid OTEL span → ct.trace_id added."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        mock_span_ctx = MagicMock()
        mock_span_ctx.is_valid = True
        mock_span_ctx.trace_id = 0xDEADBEEF

        mock_span = MagicMock()
        mock_span.get_span_context.return_value = mock_span_ctx

        # Patch at the module level: the code does `from opentelemetry import trace`,
        # which binds to the actual opentelemetry.trace module object. Patching
        # get_current_span on that object is picked up by the already-bound reference.
        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch("observability.posthog.get_context_dict", return_value={"user_id": "u1"}),
            patch("opentelemetry.trace.get_current_span", return_value=mock_span),
        ):
            from observability.posthog import track_event

            track_event("test.event")

        call_kwargs = mock_client.capture.call_args[1]
        assert "ct.trace_id" in call_kwargs["properties"]

    def test_track_event_includes_org_group(self):
        """posthog.py line 136 — org_id in context → organization group set."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch(
                "observability.posthog.get_context_dict",
                return_value={
                    "user_id": "u1",
                    "org_id": "42",
                },
            ),
        ):
            from observability.posthog import track_event

            track_event("test.event")

        call_kwargs = mock_client.capture.call_args[1]
        assert call_kwargs["groups"] == {"organization": "42"}

    def test_track_event_merges_caller_groups(self):
        """posthog.py line 138 — groups kwarg merged with org group."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch(
                "observability.posthog.get_context_dict",
                return_value={
                    "user_id": "u1",
                    "org_id": "42",
                },
            ),
        ):
            from observability.posthog import track_event

            track_event("test.event", groups={"project": "proj-99"})

        call_kwargs = mock_client.capture.call_args[1]
        assert call_kwargs["groups"]["organization"] == "42"
        assert call_kwargs["groups"]["project"] == "proj-99"

    def test_track_event_capture_exception_swallowed(self):
        """posthog.py lines 146-147 — _client.capture raises → exception logged, not raised."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        mock_client.capture.side_effect = RuntimeError("network error")
        ph._client = mock_client

        settings = _make_settings("production", "https://app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch("observability.posthog.get_context_dict", return_value={"user_id": "u1"}),
        ):
            from observability.posthog import track_event

            track_event("test.event")  # must not raise

    def test_track_event_tags_environment(self):
        """posthog.py line 104 — ct.environment property set on every event."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        ph._client = mock_client

        settings = _make_settings("demo", "https://dev-app.cognitivtrust.com")

        with (
            patch("observability.posthog.get_settings", return_value=settings),
            patch("observability.posthog.get_context_dict", return_value={"user_id": "u1"}),
        ):
            from observability.posthog import track_event

            track_event("test.event", properties={"extra": "val"})

        props = mock_client.capture.call_args[1]["properties"]
        assert props["ct.environment"] == "demo"
        assert props["extra"] == "val"

    def test_shutdown_posthog_exception_swallowed(self):
        """posthog.py lines 155-156 — shutdown raises → swallowed silently."""
        import observability.posthog as ph

        self._reset_posthog_module()

        mock_client = MagicMock()
        mock_client.shutdown.side_effect = RuntimeError("flush failed")
        ph._client = mock_client

        from observability.posthog import shutdown_posthog

        shutdown_posthog()  # must not raise
