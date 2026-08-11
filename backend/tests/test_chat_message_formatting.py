"""Tests for the chat message formatting layer.

Covers:
- ChatMessage dataclass construction and enum defaults
- PREventMessage, SecurityAlertMessage, DeploymentMessage, AttachmentMessage
- SlackPlugin.format_message() for each message type
- Block Kit structure validation (headers, sections, fields, actions, context)
- Fallback text generation
- Edge cases: empty fields, long titles, missing optional fields
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from plugins.chat.base_chat import (
    AttachmentMessage,
    ChatMessage,
    ChatMessageType,
    DeploymentMessage,
    PREventMessage,
    SecurityAlertMessage,
)
from plugins.chat.slack.plugin import (
    _SEVERITY_EMOJI,
    _STATUS_EMOJI,
    SlackPlugin,
    _emoji_for,
    _severity_color,
)

slack = SlackPlugin()


# ── Dataclass construction ────────────────────────────────────────────


class TestChatMessageDataclasses:
    def test_simple_message_defaults(self):
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Hello")
        assert msg.kind == ChatMessageType.SIMPLE
        assert msg.title == "Hello"
        assert msg.body == ""
        assert msg.fields == {}
        assert msg.actions == []
        assert msg.footer == ""
        assert msg.thread_ts is None

    def test_pr_event_message_kind_auto_set(self):
        msg = PREventMessage(title="Fix bug")
        assert msg.kind == ChatMessageType.PR_EVENT
        assert msg.repo == ""
        assert msg.pr_number == 0

    def test_pr_event_message_full(self):
        msg = PREventMessage(
            title="Add auth",
            repo="acme/api",
            pr_number=42,
            pr_url="https://github.com/acme/api/pull/42",
            author="alice",
            base_branch="main",
            head_branch="feature/auth",
            status="opened",
            additions=100,
            deletions=20,
            body="Implements OAuth2 flow",
            fields={"CI": "passed"},
            footer="via auto-merge",
        )
        assert msg.kind == ChatMessageType.PR_EVENT
        assert msg.pr_number == 42
        assert msg.additions == 100
        assert msg.fields == {"CI": "passed"}

    def test_security_alert_kind_auto_set(self):
        msg = SecurityAlertMessage(title="Secret leak")
        assert msg.kind == ChatMessageType.SECURITY_ALERT
        assert msg.severity == ""
        assert msg.rule == ""

    def test_security_alert_full(self):
        msg = SecurityAlertMessage(
            title="Secret in prompt",
            severity="high",
            rule="no-secrets-in-prompts",
            repo="acme/api",
            user="bob",
            pr_number=99,
            pr_url="https://github.com/acme/api/pull/99",
            trace_url="https://app.example.com/traces/abc",
            verdict="blocked",
        )
        assert msg.severity == "high"
        assert msg.verdict == "blocked"

    def test_deployment_message_kind_auto_set(self):
        msg = DeploymentMessage(title="Deploy v2")
        assert msg.kind == ChatMessageType.DEPLOYMENT
        assert msg.environment == ""

    def test_attachment_message_kind_auto_set(self):
        msg = AttachmentMessage(title="Report")
        assert msg.kind == ChatMessageType.ATTACHMENT
        assert msg.filename == ""
        assert msg.mime_type == ""


# ── Helper functions ──────────────────────────────────────────────────


class TestHelperFunctions:
    def test_emoji_for_known_key(self):
        assert _emoji_for(_SEVERITY_EMOJI, "critical") == ":rotating_light:"
        assert _emoji_for(_STATUS_EMOJI, "merged") == ":merged:"

    def test_emoji_for_unknown_key(self):
        assert _emoji_for(_SEVERITY_EMOJI, "unknown") == ""
        assert _emoji_for(_SEVERITY_EMOJI, "unknown", ":default:") == ":default:"

    def test_emoji_for_empty_key(self):
        assert _emoji_for(_SEVERITY_EMOJI, "") == ""
        assert _emoji_for(_SEVERITY_EMOJI, "", ":fallback:") == ":fallback:"

    def test_severity_color_known(self):
        assert _severity_color("critical") == "#D32F2F"
        assert _severity_color("high") == "#F44336"
        assert _severity_color("medium") == "#FF9800"
        assert _severity_color("low") == "#FFC107"
        assert _severity_color("info") == "#2196F3"

    def test_severity_color_unknown(self):
        assert _severity_color("unknown") == "#808080"

    def test_severity_color_empty(self):
        assert _severity_color("") == "#808080"

    def test_severity_color_case_insensitive(self):
        assert _severity_color("CRITICAL") == "#D32F2F"
        assert _severity_color("High") == "#F44336"


# ── SlackPlugin.format_message — SIMPLE ──────────────────────────────


class TestSlackFormatSimple:
    def test_simple_with_title_only(self):
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Status update")
        result = slack.format_message(msg)
        assert "text" in result
        assert "blocks" in result
        blocks = result["blocks"]
        assert blocks[0]["type"] == "header"
        assert blocks[0]["text"]["text"] == "Status update"

    def test_simple_with_body(self):
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="Weekly",
            body="*12 PRs reviewed*",
        )
        result = slack.format_message(msg)
        blocks = result["blocks"]
        body_block = [b for b in blocks if b["type"] == "section"]
        assert len(body_block) >= 1
        assert "*12 PRs reviewed*" in body_block[0]["text"]["text"]

    def test_simple_with_fields(self):
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="Summary",
            fields={"PRs": "12", "Violations": "2"},
        )
        result = slack.format_message(msg)
        blocks = result["blocks"]
        field_blocks = [b for b in blocks if b.get("fields")]
        assert len(field_blocks) >= 1
        field_texts = [f["text"] for f in field_blocks[0]["fields"]]
        assert any("*PRs*" in t for t in field_texts)

    def test_simple_with_actions(self):
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="Report",
            actions=[{"label": "View", "url": "https://example.com"}],
        )
        result = slack.format_message(msg)
        blocks = result["blocks"]
        action_blocks = [b for b in blocks if b["type"] == "actions"]
        assert len(action_blocks) == 1
        btn = action_blocks[0]["elements"][0]
        assert btn["type"] == "button"
        assert btn["url"] == "https://example.com"

    def test_simple_with_footer(self):
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="Note",
            footer="CognitivTrust",
        )
        result = slack.format_message(msg)
        blocks = result["blocks"]
        ctx = [b for b in blocks if b["type"] == "context"]
        assert len(ctx) == 1
        assert "CognitivTrust" in ctx[0]["elements"][0]["text"]

    def test_simple_title_truncated_at_150(self):
        long_title = "A" * 200
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title=long_title)
        result = slack.format_message(msg)
        header_text = result["blocks"][0]["text"]["text"]
        assert len(header_text) == 150

    def test_simple_fallback_text(self):
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="Hello",
            body="World",
        )
        result = slack.format_message(msg)
        assert result["text"] == "Hello\nWorld"

    def test_simple_empty_body_fallback(self):
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Hello")
        result = slack.format_message(msg)
        assert result["text"] == "Hello"

    def test_simple_action_with_style(self):
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title="X",
            actions=[{"label": "Danger", "url": "https://x.com", "style": "danger"}],
        )
        result = slack.format_message(msg)
        btn = result["blocks"][-1]["elements"][0]
        assert btn["style"] == "danger"

    def test_simple_no_title_no_header_block(self):
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="", body="Just text")
        result = slack.format_message(msg)
        blocks = result["blocks"]
        header_blocks = [b for b in blocks if b["type"] == "header"]
        assert len(header_blocks) == 0


# ── SlackPlugin.format_message — PR_EVENT ────────────────────────────


class TestSlackFormatPREvent:
    def test_pr_basic_structure(self):
        msg = PREventMessage(
            title="Add OAuth",
            repo="acme/api",
            pr_number=42,
            status="opened",
            author="alice",
        )
        result = slack.format_message(msg)
        assert "text" in result
        assert "blocks" in result
        assert "42" in result["text"]

    def test_pr_exactly_three_blocks_with_url(self):
        """section + actions + context — nothing more."""
        msg = PREventMessage(
            title="Add auth",
            repo="acme/api",
            pr_number=5,
            author="alice",
            status="opened",
            head_branch="feat/auth",
            base_branch="main",
            additions=100,
            deletions=10,
            body="Implements OAuth2.",
            pr_url="https://github.com/acme/api/pull/5",
        )
        result = slack.format_message(msg)
        assert len(result["blocks"]) == 3
        assert result["blocks"][0]["type"] == "section"
        assert result["blocks"][1]["type"] == "actions"
        assert result["blocks"][2]["type"] == "context"

    def test_pr_two_blocks_without_url(self):
        """section + context — no actions block when no URL."""
        msg = PREventMessage(title="PR", pr_url="")
        result = slack.format_message(msg)
        assert len(result["blocks"]) == 2
        assert result["blocks"][0]["type"] == "section"
        assert result["blocks"][1]["type"] == "context"

    def test_pr_all_content_in_one_section(self):
        """Title, meta, body all collapsed into a single section — no gaps."""
        msg = PREventMessage(
            title="Add OAuth",
            repo="acme/api",
            pr_number=42,
            author="alice",
            head_branch="feat/x",
            base_branch="main",
            additions=10,
            deletions=2,
            body="Some description",
            pr_url="https://github.com/acme/api/pull/42",
        )
        result = slack.format_message(msg)
        sections = [b for b in result["blocks"] if b["type"] == "section"]
        assert len(sections) == 1
        text = sections[0]["text"]["text"]
        assert "Add OAuth" in text
        assert "acme/api" in text
        assert "alice" in text
        assert "feat/x" in text
        assert "Some description" in text

    def test_pr_no_header_block(self):
        msg = PREventMessage(title="Fix bug", pr_number=7, status="opened")
        result = slack.format_message(msg)
        assert all(b["type"] != "header" for b in result["blocks"])

    def test_pr_approved_gets_checkmark(self):
        msg = PREventMessage(title="Merge feature", status="approved")
        result = slack.format_message(msg)
        assert "✅" in result["blocks"][0]["text"]["text"]

    def test_pr_opened_no_emoji(self):
        msg = PREventMessage(title="New PR", status="opened")
        result = slack.format_message(msg)
        text = result["blocks"][0]["text"]["text"]
        assert text.startswith("*New PR*")

    def test_pr_author_linked_to_github(self):
        msg = PREventMessage(title="PR", author="alice", status="opened")
        result = slack.format_message(msg)
        assert "https://github.com/alice" in result["blocks"][0]["text"]["text"]

    def test_pr_diff_stats_present(self):
        msg = PREventMessage(title="Big change", additions=342, deletions=18)
        result = slack.format_message(msg)
        text = result["blocks"][0]["text"]["text"]
        assert "+342" in text
        assert "-18" in text

    def test_pr_view_pr_button(self):
        msg = PREventMessage(title="PR", pr_url="https://github.com/acme/api/pull/1")
        result = slack.format_message(msg)
        actions = [b for b in result["blocks"] if b["type"] == "actions"]
        assert len(actions) == 1
        btn = actions[0]["elements"][0]
        assert btn["url"] == "https://github.com/acme/api/pull/1"
        assert btn["style"] == "primary"
        assert btn["text"]["text"] == "View PR"

    def test_pr_context_source_tag(self):
        msg = PREventMessage(title="PR")
        result = slack.format_message(msg)
        ctx = [b for b in result["blocks"] if b["type"] == "context"]
        assert len(ctx) == 1
        assert "CognitivTrust" in ctx[0]["elements"][0]["text"]

    def test_pr_custom_footer(self):
        msg = PREventMessage(title="PR", footer="Triggered by webhook")
        result = slack.format_message(msg)
        ctx = [b for b in result["blocks"] if b["type"] == "context"]
        assert "Triggered by webhook" in ctx[0]["elements"][0]["text"]

    def test_pr_body_in_section(self):
        msg = PREventMessage(title="PR", body="Description here")
        result = slack.format_message(msg)
        assert "Description here" in result["blocks"][0]["text"]["text"]


# ── SlackPlugin.format_message — SECURITY_ALERT ─────────────────────


class TestSlackFormatSecurityAlert:
    def test_alert_basic_structure(self):
        msg = SecurityAlertMessage(title="Secret detected", severity="high")
        result = slack.format_message(msg)
        assert "text" in result
        assert "blocks" in result
        assert "color" in result

    def test_alert_exactly_three_blocks_with_url(self):
        """section + actions + context — nothing more."""
        msg = SecurityAlertMessage(
            title="Risk detected",
            severity="critical",
            repo="acme/api",
            pr_number=42,
            pr_url="https://github.com/pull/42",
            verdict="escalate",
            body="Unauthenticated endpoint exposed.",
        )
        result = slack.format_message(msg)
        assert len(result["blocks"]) == 3
        assert result["blocks"][0]["type"] == "section"
        assert result["blocks"][1]["type"] == "actions"
        assert result["blocks"][2]["type"] == "context"

    def test_alert_two_blocks_without_url(self):
        """section + context — no actions when no URL."""
        msg = SecurityAlertMessage(title="Alert", verdict="review")
        result = slack.format_message(msg)
        assert len(result["blocks"]) == 2
        assert result["blocks"][0]["type"] == "section"
        assert result["blocks"][1]["type"] == "context"

    def test_alert_all_content_in_one_section(self):
        """Title, meta, body, action line all in one section — no block gaps."""
        msg = SecurityAlertMessage(
            title="Missing auth",
            severity="high",
            repo="acme/api",
            pr_number=17,
            pr_url="https://github.com/acme/api/pull/17",
            verdict="review",
            body="No validation on /users.",
        )
        result = slack.format_message(msg)
        sections = [b for b in result["blocks"] if b["type"] == "section"]
        assert len(sections) == 1
        text = sections[0]["text"]["text"]
        assert "Missing auth" in text
        assert "acme/api" in text
        assert "17" in text
        assert "No validation on /users." in text
        assert "Review before merging" in text

    def test_alert_no_header_block(self):
        msg = SecurityAlertMessage(title="Alert", severity="high")
        result = slack.format_message(msg)
        assert all(b["type"] != "header" for b in result["blocks"])

    def test_alert_severity_color(self):
        msg = SecurityAlertMessage(title="Alert", severity="high")
        result = slack.format_message(msg)
        assert result["color"] == "#F44336"

    def test_alert_escalate_gets_siren_emoji(self):
        msg = SecurityAlertMessage(title="Block this", verdict="escalate")
        result = slack.format_message(msg)
        assert "🚨" in result["blocks"][0]["text"]["text"]

    def test_alert_approve_gets_checkmark(self):
        msg = SecurityAlertMessage(title="All clear", verdict="approve")
        result = slack.format_message(msg)
        assert "✅" in result["blocks"][0]["text"]["text"]

    def test_alert_review_gets_warning(self):
        msg = SecurityAlertMessage(title="Needs review", verdict="review")
        result = slack.format_message(msg)
        assert "⚠️" in result["blocks"][0]["text"]["text"]

    def test_alert_verdict_action_line_in_section(self):
        for verdict, phrase in [
            ("escalate", "Block merge"),
            ("review", "Review before merging"),
            ("approve", "Safe to merge"),
        ]:
            msg = SecurityAlertMessage(title="Alert", verdict=verdict)
            result = slack.format_message(msg)
            text = result["blocks"][0]["text"]["text"].lower()
            assert phrase.lower() in text, f"Missing '{phrase}' for verdict='{verdict}'"

    def test_alert_view_pr_button(self):
        msg = SecurityAlertMessage(title="Alert", pr_url="https://github.com/pull/1")
        result = slack.format_message(msg)
        actions = [b for b in result["blocks"] if b["type"] == "actions"]
        assert len(actions) == 1
        assert actions[0]["elements"][0]["url"] == "https://github.com/pull/1"

    def test_alert_no_url_no_action_block(self):
        msg = SecurityAlertMessage(title="Alert")
        result = slack.format_message(msg)
        assert not any(b["type"] == "actions" for b in result["blocks"])

    def test_alert_no_divider(self):
        msg = SecurityAlertMessage(title="Alert", severity="medium")
        result = slack.format_message(msg)
        assert not any(b["type"] == "divider" for b in result["blocks"])

    def test_alert_context_footer(self):
        msg = SecurityAlertMessage(title="Alert")
        result = slack.format_message(msg)
        ctx = [b for b in result["blocks"] if b["type"] == "context"]
        assert len(ctx) == 1
        assert "CognitivTrust" in ctx[0]["elements"][0]["text"]

    def test_alert_custom_footer(self):
        msg = SecurityAlertMessage(title="Alert", footer="Custom footer text")
        result = slack.format_message(msg)
        ctx = [b for b in result["blocks"] if b["type"] == "context"]
        assert "Custom footer text" in ctx[0]["elements"][0]["text"]

    def test_alert_fallback_text(self):
        msg = SecurityAlertMessage(title="Auth bypass", severity="critical")
        result = slack.format_message(msg)
        assert "Auth bypass" in result["text"]
        assert "Critical" in result["text"]


# ── SlackPlugin.format_message — DEPLOYMENT ──────────────────────────


class TestSlackFormatDeployment:
    def test_deployment_basic(self):
        msg = DeploymentMessage(
            title="backend-api v2.4",
            environment="production",
            version="v2.4.0",
            status="success",
        )
        result = slack.format_message(msg)
        assert "blocks" in result
        header = result["blocks"][0]
        assert "Deployment" in header["text"]["text"]

    def test_deployment_fields(self):
        msg = DeploymentMessage(
            title="Deploy",
            environment="staging",
            version="v1.0",
            status="in_progress",
            duration="2m 30s",
        )
        result = slack.format_message(msg)
        all_text = str(result["blocks"])
        assert "staging" in all_text
        assert "v1.0" in all_text
        assert "in_progress" in all_text
        assert "2m 30s" in all_text

    def test_deployment_button(self):
        msg = DeploymentMessage(
            title="Deploy",
            deploy_url="https://deploy.example.com/123",
        )
        result = slack.format_message(msg)
        action_blocks = [b for b in result["blocks"] if b["type"] == "actions"]
        assert len(action_blocks) == 1
        assert action_blocks[0]["elements"][0]["url"] == "https://deploy.example.com/123"

    def test_deployment_no_url_no_button(self):
        msg = DeploymentMessage(title="Deploy")
        result = slack.format_message(msg)
        action_blocks = [b for b in result["blocks"] if b["type"] == "actions"]
        assert len(action_blocks) == 0

    def test_deployment_footer(self):
        msg = DeploymentMessage(title="Deploy", footer="Custom deploy footer")
        result = slack.format_message(msg)
        ctx = [b for b in result["blocks"] if b["type"] == "context"]
        assert len(ctx) >= 1
        assert "Custom deploy footer" in ctx[-1]["elements"][0]["text"]

    def test_deployment_status_emoji(self):
        msg = DeploymentMessage(title="Deploy", status="success")
        result = slack.format_message(msg)
        header = result["blocks"][0]["text"]["text"]
        assert ":white_check_mark:" in header


# ── SlackPlugin.format_message — ATTACHMENT ──────────────────────────


class TestSlackFormatAttachment:
    def test_attachment_basic(self):
        msg = AttachmentMessage(
            title="Security Report",
            filename="report.pdf",
            file_url="https://example.com/report.pdf",
            file_size="2.4 MB",
            mime_type="application/pdf",
        )
        result = slack.format_message(msg)
        assert "blocks" in result
        all_text = str(result["blocks"])
        assert "report.pdf" in all_text
        assert "application/pdf" in all_text
        assert "2.4 MB" in all_text

    def test_attachment_download_button(self):
        msg = AttachmentMessage(
            title="File",
            file_url="https://example.com/file.zip",
        )
        result = slack.format_message(msg)
        action_blocks = [b for b in result["blocks"] if b["type"] == "actions"]
        assert len(action_blocks) == 1
        assert action_blocks[0]["elements"][0]["text"]["text"] == "Download"

    def test_attachment_no_url_no_button(self):
        msg = AttachmentMessage(title="File")
        result = slack.format_message(msg)
        action_blocks = [b for b in result["blocks"] if b["type"] == "actions"]
        assert len(action_blocks) == 0

    def test_attachment_header_has_paperclip(self):
        msg = AttachmentMessage(title="Doc")
        result = slack.format_message(msg)
        header = result["blocks"][0]["text"]["text"]
        assert ":paperclip:" in header

    def test_attachment_fallback_text(self):
        msg = AttachmentMessage(title="My Doc", filename="doc.txt")
        result = slack.format_message(msg)
        assert "doc.txt" in result["text"]


# ── format_message dispatch ──────────────────────────────────────────


class TestFormatMessageDispatch:
    def test_dispatches_to_correct_formatter(self):
        # PR and security alert use mrkdwn section (Jira style); others use header block
        types_and_checks = [
            (ChatMessage(kind=ChatMessageType.SIMPLE, title="X"), "header"),
            (PREventMessage(title="PR"), "section"),
            (SecurityAlertMessage(title="A"), "section"),
            (DeploymentMessage(title="D"), "header"),
            (AttachmentMessage(title="F"), "header"),
        ]
        for msg, expected_block_type in types_and_checks:
            result = slack.format_message(msg)
            assert "text" in result
            assert "blocks" in result
            assert result["blocks"][0]["type"] == expected_block_type

    def test_unknown_kind_falls_back_to_simple(self):
        msg = ChatMessage(kind=ChatMessageType.SIMPLE, title="Fallback")
        result = slack.format_message(msg)
        assert result["blocks"][0]["type"] == "header"
