"""High-fidelity tests for the lead-capture endpoint (POST /v1/leads) and its
private helpers.  All external I/O is mocked; no real network or SMTP traffic
is generated.

Coverage targets
────────────────
api/v1/routes/leads.py  →  every reachable branch in capture_lead,
                            _slack_via_bot, _slack_via_webhook,
                            _send_lead_email, _build_lead_html.
"""

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from api.app import app

# Keep a reference to the real AsyncClient *before* any test patches it on the
# shared httpx module.  Patching leads.httpx.AsyncClient mutates that module
# attribute, so the MockTransport factory must use this snapshot instead.
_RealAsyncClient = httpx.AsyncClient

client = TestClient(app)

VALID_LEAD = {
    "name": "Alice Tester",
    "email": "alice@acme.com",
    "company": "Acme Corp",
    "use_case": "CI/CD automation",
    "message": "We want to try the platform.",
}

# ── helpers ────────────────────────────────────────────────────────────────────


def _post_lead(payload=None, **overrides):
    body = {**VALID_LEAD, **(payload or {}), **overrides}
    return client.post("/v1/leads", json=body)


def _env_without(*keys):
    """Return a copy of os.environ with the given keys removed."""
    return {k: v for k, v in os.environ.items() if k not in keys}


def _mock_transport(handler):
    """Return an AsyncClient factory whose transport calls *handler*."""
    transport = httpx.MockTransport(handler)

    def factory(*args, **kwargs):
        return _RealAsyncClient(*args, transport=transport, **kwargs)

    return factory


# ── LeadCreate model ───────────────────────────────────────────────────────────


class TestLeadCreateModel:
    def test_all_required_fields_accepted(self):
        from api.v1.routes.leads import LeadCreate

        lead = LeadCreate(**VALID_LEAD)
        assert lead.name == "Alice Tester"
        assert lead.email == "alice@acme.com"
        assert lead.company == "Acme Corp"
        assert lead.use_case == "CI/CD automation"

    def test_message_defaults_to_none(self):
        from api.v1.routes.leads import LeadCreate

        data = {k: v for k, v in VALID_LEAD.items() if k != "message"}
        lead = LeadCreate(**data)
        assert lead.message is None

    def test_unicode_fields_accepted(self):
        from api.v1.routes.leads import LeadCreate

        lead = LeadCreate(
            name="日本語テスト",
            email="unicode@example.com",
            company="Ünïcödé Corp",
            use_case="国際化",
        )
        assert "日本語" in lead.name
        assert "Ünïcödé" in lead.company


# ── HTTP validation ────────────────────────────────────────────────────────────


class TestCaptureLeadValidation:
    def test_valid_payload_returns_200(self):
        r = _post_lead()
        assert r.status_code == 200

    def test_response_has_status_and_message_keys(self):
        r = _post_lead()
        body = r.json()
        assert set(body.keys()) == {"status", "message"}
        assert body["status"] == "success"
        assert isinstance(body["message"], str)

    def test_optional_message_omitted(self):
        payload = {k: v for k, v in VALID_LEAD.items() if k != "message"}
        r = client.post("/v1/leads", json=payload)
        assert r.status_code == 200

    def test_empty_message_accepted(self):
        r = _post_lead(message="")
        assert r.status_code == 200

    def test_missing_name_returns_422(self):
        r = client.post("/v1/leads", json={k: v for k, v in VALID_LEAD.items() if k != "name"})
        assert r.status_code == 422

    def test_missing_email_returns_422(self):
        r = client.post("/v1/leads", json={k: v for k, v in VALID_LEAD.items() if k != "email"})
        assert r.status_code == 422

    def test_invalid_email_returns_422(self):
        r = _post_lead(email="not-an-email")
        assert r.status_code == 422

    def test_missing_company_returns_422(self):
        r = client.post("/v1/leads", json={k: v for k, v in VALID_LEAD.items() if k != "company"})
        assert r.status_code == 422

    def test_missing_use_case_returns_422(self):
        r = client.post("/v1/leads", json={k: v for k, v in VALID_LEAD.items() if k != "use_case"})
        assert r.status_code == 422

    def test_empty_body_returns_422(self):
        r = client.post("/v1/leads", json={})
        assert r.status_code == 422

    def test_unicode_lead_accepted(self):
        r = _post_lead(name="日本語テスト", company="Ünïcödé Corp", use_case="国際化テスト")
        assert r.status_code == 200


# ── capture_lead orchestration / env-driven branching ─────────────────────────


class TestCaptureLeadOrchestration:
    """Verify that capture_lead routes to the correct helpers based on env vars.

    Helpers (_slack_via_bot, _slack_via_webhook) are AsyncMock'd here so we
    assert *routing* only.  The real helper implementations are exercised in
    TestSlackViaBot / TestSlackViaWebhook below.
    """

    def test_bot_called_with_correct_token_and_channel(self):
        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-real", "SLACK_LEADS_CHANNEL": "#leads"}),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock(return_value=True)) as mock_bot,
        ):
            r = _post_lead()
        assert r.status_code == 200
        mock_bot.assert_called_once()
        args = mock_bot.call_args[0]
        assert args[0] == "xoxb-real"
        assert args[1] == "#leads"

    def test_slack_text_passed_to_bot_contains_lead_fields(self):
        """capture_lead must embed all lead fields in the Slack message text."""
        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-x", "SLACK_LEADS_CHANNEL": "#leads"}),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock(return_value=True)) as mock_bot,
        ):
            _post_lead()
        slack_text = mock_bot.call_args[0][2]
        assert "Alice Tester" in slack_text
        assert "alice@acme.com" in slack_text
        assert "Acme Corp" in slack_text
        assert "CI/CD automation" in slack_text
        assert "We want to try the platform." in slack_text

    def test_slack_text_shows_na_when_message_is_none(self):
        payload = {k: v for k, v in VALID_LEAD.items() if k != "message"}
        with (
            patch.dict(os.environ, {"SLACK_BOT_TOKEN": "xoxb-x", "SLACK_LEADS_CHANNEL": "#leads"}),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock(return_value=True)) as mock_bot,
        ):
            client.post("/v1/leads", json=payload)
        assert "N/A" in mock_bot.call_args[0][2]

    def test_bot_not_called_when_channel_is_missing(self):
        """Token present but SLACK_LEADS_CHANNEL absent → bot branch skipped."""
        env = _env_without("SLACK_LEADS_CHANNEL", "SLACK_LEADS_WEBHOOK_URL")
        env["SLACK_BOT_TOKEN"] = "xoxb-x"
        with (
            patch.dict(os.environ, env, clear=True),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock()) as mock_bot,
        ):
            _post_lead()
        mock_bot.assert_not_called()

    def test_bot_not_called_when_token_is_missing(self):
        """Channel present but SLACK_BOT_TOKEN absent → bot branch skipped."""
        env = _env_without("SLACK_BOT_TOKEN", "SLACK_LEADS_WEBHOOK_URL")
        env["SLACK_LEADS_CHANNEL"] = "#leads"
        with (
            patch.dict(os.environ, env, clear=True),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock()) as mock_bot,
        ):
            _post_lead()
        mock_bot.assert_not_called()

    def test_webhook_not_called_when_bot_succeeds(self):
        """Once bot returns True the webhook must NOT be called (short-circuit)."""
        with (
            patch.dict(
                os.environ,
                {
                    "SLACK_BOT_TOKEN": "xoxb-x",
                    "SLACK_LEADS_CHANNEL": "#leads",
                    "SLACK_LEADS_WEBHOOK_URL": "https://hooks.slack.com/fake",
                },
            ),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock(return_value=True)),
            patch("api.v1.routes.leads._slack_via_webhook", new=AsyncMock()) as mock_wh,
        ):
            _post_lead()
        mock_wh.assert_not_called()

    def test_webhook_called_with_correct_url_when_bot_fails(self):
        with (
            patch.dict(
                os.environ,
                {
                    "SLACK_BOT_TOKEN": "xoxb-bad",
                    "SLACK_LEADS_CHANNEL": "#leads",
                    "SLACK_LEADS_WEBHOOK_URL": "https://hooks.slack.com/services/T/B/x",
                },
            ),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock(return_value=False)),
            patch("api.v1.routes.leads._slack_via_webhook", new=AsyncMock(return_value=True)) as mock_wh,
        ):
            r = _post_lead()
        assert r.status_code == 200
        mock_wh.assert_called_once()
        assert mock_wh.call_args[0][0] == "https://hooks.slack.com/services/T/B/x"

    def test_webhook_called_with_slack_text_containing_lead_fields(self):
        env = _env_without("SLACK_BOT_TOKEN", "SLACK_LEADS_CHANNEL")
        env["SLACK_LEADS_WEBHOOK_URL"] = "https://hooks.slack.com/services/T/B/x"
        with (
            patch.dict(os.environ, env, clear=True),
            patch("api.v1.routes.leads._slack_via_webhook", new=AsyncMock(return_value=True)) as mock_wh,
        ):
            _post_lead()
        slack_text = mock_wh.call_args[0][1]
        assert "Alice Tester" in slack_text
        assert "alice@acme.com" in slack_text

    def test_webhook_called_when_no_bot_credentials(self):
        env = _env_without("SLACK_BOT_TOKEN", "SLACK_LEADS_CHANNEL")
        env["SLACK_LEADS_WEBHOOK_URL"] = "https://hooks.slack.com/fake"
        with (
            patch.dict(os.environ, env, clear=True),
            patch("api.v1.routes.leads._slack_via_bot", new=AsyncMock()) as mock_bot,
            patch("api.v1.routes.leads._slack_via_webhook", new=AsyncMock(return_value=True)) as mock_wh,
        ):
            _post_lead()
        mock_bot.assert_not_called()
        mock_wh.assert_called_once()

    def test_no_webhook_url_means_webhook_not_called(self):
        env = _env_without("SLACK_BOT_TOKEN", "SLACK_LEADS_CHANNEL", "SLACK_LEADS_WEBHOOK_URL")
        with (
            patch.dict(os.environ, env, clear=True),
            patch("api.v1.routes.leads._slack_via_webhook", new=AsyncMock()) as mock_wh,
        ):
            _post_lead()
        mock_wh.assert_not_called()

    def test_all_channels_absent_still_returns_200(self):
        env = _env_without(
            "SLACK_BOT_TOKEN",
            "SLACK_LEADS_CHANNEL",
            "SLACK_LEADS_WEBHOOK_URL",
            "SMTP_HOST",
            "LEADS_NOTIFICATION_EMAIL",
        )
        with patch.dict(os.environ, env, clear=True):
            r = _post_lead()
        assert r.status_code == 200
        assert r.json()["status"] == "success"


# ── capture_lead email path ────────────────────────────────────────────────────


class TestCaptureLeadEmailPath:
    def test_smtp_configured_calls_send_email(self):
        with (
            patch.dict(
                os.environ,
                {
                    "SMTP_HOST": "smtp.example.com",
                    "SMTP_FROM": "noreply@example.com",
                    "LEADS_NOTIFICATION_EMAIL": "team@example.com",
                },
            ),
            patch("shared.email.smtplib.SMTP") as mock_smtp,
        ):
            mock_srv = MagicMock()
            mock_smtp.return_value.__enter__ = MagicMock(return_value=mock_srv)
            mock_smtp.return_value.__exit__ = MagicMock(return_value=False)
            r = _post_lead()
        assert r.status_code == 200
        mock_smtp.assert_called_once()

    def test_email_exception_does_not_crash_endpoint(self):
        with patch("api.v1.routes.leads._send_lead_email", side_effect=RuntimeError("SMTP down")):
            r = _post_lead()
        assert r.status_code == 200
        assert r.json()["status"] == "success"


# ── _build_lead_html ───────────────────────────────────────────────────────────


class TestBuildLeadHtml:
    def _html(self, **overrides):
        from api.v1.routes.leads import LeadCreate, _build_lead_html

        return _build_lead_html(LeadCreate(**{**VALID_LEAD, **overrides}))

    def test_contains_name(self):
        assert "Alice Tester" in self._html()

    def test_contains_email_with_mailto_link(self):
        html = self._html()
        assert "alice@acme.com" in html
        assert "mailto:alice@acme.com" in html

    def test_contains_company(self):
        assert "Acme Corp" in self._html()

    def test_contains_use_case(self):
        assert "CI/CD automation" in self._html()

    def test_contains_message_when_provided(self):
        assert "We want to try the platform." in self._html()

    def test_message_none_renders_na(self):
        from api.v1.routes.leads import LeadCreate, _build_lead_html

        lead = LeadCreate(**{k: v for k, v in VALID_LEAD.items() if k != "message"})
        assert "N/A" in _build_lead_html(lead)

    def test_is_valid_html_fragment(self):
        html = self._html()
        assert html.startswith("<div")
        assert "<table" in html
        assert "</div>" in html

    def test_unicode_name_preserved(self):
        html = self._html(name="日本語テスト", email="uni@example.com")
        assert "日本語テスト" in html

    def test_unicode_company_preserved(self):
        assert "Ünïcödé Corp" in self._html(company="Ünïcödé Corp")


# ── _send_lead_email ───────────────────────────────────────────────────────────


class TestSendLeadEmail:
    def test_skips_silently_when_no_address_configured(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        env = _env_without("LEADS_NOTIFICATION_EMAIL")
        with patch.dict(os.environ, env, clear=True):
            _send_lead_email(lead)  # must not raise

    def test_calls_send_email_with_correct_recipient(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "team@example.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        mock_send.assert_called_once()
        assert mock_send.call_args.kwargs["recipients"] == ["team@example.com"]

    def test_multiple_recipients_split_by_comma(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "a@x.com, b@x.com, c@x.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        assert mock_send.call_args.kwargs["recipients"] == ["a@x.com", "b@x.com", "c@x.com"]

    def test_subject_contains_name_company_and_use_case(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "team@example.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        subject = mock_send.call_args.kwargs["subject"]
        assert "Alice Tester" in subject
        assert "Acme Corp" in subject
        assert "CI/CD automation" in subject

    def test_reply_to_is_lead_email(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "team@example.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        assert mock_send.call_args.kwargs["reply_to"] == "alice@acme.com"

    def test_html_body_contains_all_lead_fields(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "team@example.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        html = mock_send.call_args.kwargs["html"]
        assert "Alice Tester" in html
        assert "alice@acme.com" in html
        assert "Acme Corp" in html

    def test_text_body_contains_all_lead_fields(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**VALID_LEAD)
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "team@example.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        text = mock_send.call_args.kwargs["text"]
        assert "Alice Tester" in text
        assert "alice@acme.com" in text
        assert "Acme Corp" in text

    def test_text_body_shows_na_when_message_is_none(self):
        from api.v1.routes.leads import LeadCreate, _send_lead_email

        lead = LeadCreate(**{k: v for k, v in VALID_LEAD.items() if k != "message"})
        with (
            patch.dict(os.environ, {"LEADS_NOTIFICATION_EMAIL": "team@example.com"}),
            patch("api.v1.routes.leads.send_email") as mock_send,
        ):
            _send_lead_email(lead)
        assert "N/A" in mock_send.call_args.kwargs["text"]


# ── _slack_via_bot (real httpx code, transport mocked) ────────────────────────


class TestSlackViaBot:
    """Run the real async _slack_via_bot logic; only the HTTP layer is stubbed."""

    def test_returns_true_on_ok_response(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_bot

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": True})

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_bot("xoxb-test", "#leads", "hello", lead))
        assert result is True

    def test_posts_to_slack_api_url(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_bot

        lead = LeadCreate(**VALID_LEAD)
        captured = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured["url"] = str(req.url)
            return httpx.Response(200, json={"ok": True})

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            asyncio.run(_slack_via_bot("xoxb-test", "#leads", "hello", lead))
        assert captured["url"] == "https://slack.com/api/chat.postMessage"

    def test_sends_bearer_token_in_authorization_header(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_bot

        lead = LeadCreate(**VALID_LEAD)
        captured = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured["auth"] = req.headers.get("authorization", "")
            return httpx.Response(200, json={"ok": True})

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            asyncio.run(_slack_via_bot("xoxb-secret", "#leads", "hello", lead))
        assert captured["auth"] == "Bearer xoxb-secret"

    def test_sends_channel_and_text_in_json_body(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_bot

        lead = LeadCreate(**VALID_LEAD)
        captured = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured["body"] = json.loads(req.content)
            return httpx.Response(200, json={"ok": True})

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            asyncio.run(_slack_via_bot("xoxb-test", "#dev-leads", "my text", lead))
        assert captured["body"]["channel"] == "#dev-leads"
        assert captured["body"]["text"] == "my text"

    def test_returns_false_when_ok_is_false(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_bot

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"ok": False, "error": "channel_not_found"})

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_bot("xoxb-test", "#bad", "hello", lead))
        assert result is False

    def test_returns_false_on_network_exception(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_bot

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            raise OSError("Connection refused")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_bot("xoxb-test", "#leads", "hello", lead))
        assert result is False


# ── _slack_via_webhook (real httpx code, transport mocked) ────────────────────


class TestSlackViaWebhook:
    def test_returns_true_on_200(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_webhook

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="ok")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_webhook("https://hooks.slack.com/services/T/B/x", "msg", lead))
        assert result is True

    def test_posts_to_supplied_webhook_url(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_webhook

        lead = LeadCreate(**VALID_LEAD)
        captured = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured["url"] = str(req.url)
            return httpx.Response(200, text="ok")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            asyncio.run(_slack_via_webhook("https://hooks.slack.com/services/T/B/x", "msg", lead))
        assert captured["url"] == "https://hooks.slack.com/services/T/B/x"

    def test_sends_text_as_json_body(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_webhook

        lead = LeadCreate(**VALID_LEAD)
        captured = {}

        def handler(req: httpx.Request) -> httpx.Response:
            captured["body"] = json.loads(req.content)
            return httpx.Response(200, text="ok")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            asyncio.run(_slack_via_webhook("https://hooks.slack.com/services/T/B/x", "hello world", lead))
        assert captured["body"] == {"text": "hello world"}

    def test_returns_false_on_400(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_webhook

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(400, text="Bad Request")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_webhook("https://hooks.slack.com/services/T/B/x", "msg", lead))
        assert result is False

    def test_returns_false_on_403(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_webhook

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text="Forbidden")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_webhook("https://hooks.slack.com/services/T/B/x", "msg", lead))
        assert result is False

    def test_returns_false_on_network_exception(self):
        from api.v1.routes.leads import LeadCreate, _slack_via_webhook

        lead = LeadCreate(**VALID_LEAD)

        def handler(req: httpx.Request) -> httpx.Response:
            raise TimeoutError("Timeout")

        with patch("api.v1.routes.leads.httpx.AsyncClient", side_effect=_mock_transport(handler)):
            result = asyncio.run(_slack_via_webhook("https://hooks.slack.com/services/T/B/x", "msg", lead))
        assert result is False
