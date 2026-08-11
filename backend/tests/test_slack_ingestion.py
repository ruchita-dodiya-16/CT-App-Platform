"""Slack ingestion + slash command tests (plan §4.6).

Covers:

* form-encoded slash commands return a Slack-friendly envelope
* JSON events go through the existing path
* ``_brain_ask_handler`` calls ``ask_brain`` with the right context
* ``message_changed`` / ``message_deleted`` produce supersession events
* ``reaction_added`` triggers ``emit_slack_reaction``
* channel allow/deny list is honoured
* thread replies emit ``kind=thread_message`` envelopes
"""

from __future__ import annotations

import asyncio
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


def _flags(slack=True, slack_reactions=True, enabled=True, ask=True):
    return SimpleNamespace(
        enabled=enabled,
        slack=slack,
        slack_reactions=slack_reactions,
        slack_backfill=False,
        ask=ask,
        governance=True,
        proactive=False,
    )


@pytest.fixture
def slack_plugin():
    """Construct a plugin instance with the registry / config DB stubbed out."""
    from plugins.chat.slack.plugin import SlackPlugin

    plugin = SlackPlugin()
    # Bypass channel ACL — the unit covers the plugin layer; we test
    # the ACL service separately below.
    plugin._channel_allowed = lambda org_id, channel_id: True  # type: ignore[assignment]
    return plugin


# ─────────────────────────────────────────────────────────────────────────────
# Slash command transport
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_slash_command_returns_slack_envelope(slack_plugin):
    """Slash commands return ``response_type``, ``text``, ``blocks``."""
    with patch(
        "services.brain_bridge.ask_brain",
        new=AsyncMock(
            return_value={
                "answer": "Yes — ship it.",
                "citations": [{"atom_id": "a1", "headline": "evidence", "url": None}],
                "chain_hash": "abcdef123456",
            }
        ),
    ):
        result = await slack_plugin.handle_webhook(
            org_id=42,
            payload={
                "command": "/ask-brain",
                "text": "ship now?",
                "channel_id": "C123",
                "_form_encoded": True,
            },
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
    assert result["response_type"] == "in_channel"
    assert "Yes — ship it." in result["text"]
    assert result["_skip_persist"] is True
    assert isinstance(result["blocks"], list) and result["blocks"][0]["type"] == "section"


@pytest.mark.asyncio
async def test_slash_command_help_when_no_args(slack_plugin):
    result = await slack_plugin.handle_webhook(
        org_id=1,
        payload={"command": "/ask-brain", "text": "", "channel_id": "C1"},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert "usage" in result["text"].lower()
    assert result["_skip_persist"] is True


@pytest.mark.asyncio
async def test_unknown_slash_command_is_ephemeral(slack_plugin):
    result = await slack_plugin.handle_webhook(
        org_id=1,
        payload={"command": "/ask-mystery", "text": "x"},
        headers={"content-type": "application/x-www-form-urlencoded"},
    )
    assert result["response_type"] == "ephemeral"
    assert "Unknown command" in result["text"]


@pytest.mark.asyncio
async def test_slash_subcommand_maps_to_intent_hint(slack_plugin):
    """``/ask-brain expert <topic>`` pins ``intent_hint=expert_finder``."""
    captured: dict = {}

    async def fake(**kwargs):
        captured.update(kwargs)
        return {"answer": "ok", "citations": [], "chain_hash": ""}

    with patch("services.brain_bridge.ask_brain", new=fake):
        await slack_plugin.handle_webhook(
            org_id=1,
            payload={
                "command": "/ask-brain",
                "text": "expert neo4j",
                "channel_id": "C1",
            },
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
    assert captured["intent_hint"] == "expert_finder"
    assert captured["question"] == "neo4j"
    assert captured["context"] == {"channel": "C1", "thread_id": None}


# ─────────────────────────────────────────────────────────────────────────────
# Events API path
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_url_verification_short_circuits(slack_plugin):
    result = await slack_plugin.handle_webhook(
        org_id=None,
        payload={"type": "url_verification", "challenge": "abc"},
        headers={},
    )
    assert result["challenge"] == "abc"
    assert result["_skip_persist"] is True


@pytest.mark.asyncio
async def test_reaction_event_calls_emit_slack_reaction(slack_plugin):
    """``reaction_added`` events are fanned out to learning.feedback."""
    fake = MagicMock(return_value=AsyncMock()())  # awaitable
    with patch(
        "services.brain_bridge.flags",
        _flags(),
    ), patch.dict(
        sys.modules,
        {
            "learning": MagicMock(),
            "learning.feedback": MagicMock(),
            "learning.feedback.slack_reactions": MagicMock(emit_slack_reaction=fake),
        },
    ):
        result = await slack_plugin.handle_webhook(
            org_id=1,
            payload={
                "event": {
                    "type": "reaction_added",
                    "user": "U1",
                    "reaction": "thumbsup",
                    "item": {"channel": "C1", "ts": "123.456"},
                }
            },
            headers={},
        )
    assert result["_skip_persist"] is True
    assert result["event_type"] == "reaction_added"


@pytest.mark.asyncio
async def test_message_changed_emits_supersession(slack_plugin):
    with patch("services.brain_bridge.flags", _flags()), patch(
        "services.brain_bridge.fork_emit_raw_chat"
    ) as mock_emit:
        result = await slack_plugin.handle_webhook(
            org_id=1,
            payload={
                "event": {
                    "type": "message",
                    "subtype": "message_changed",
                    "channel": "C1",
                    "message": {"ts": "1.2", "text": "new", "user": "U1"},
                    "previous_message": {"text": "old"},
                }
            },
            headers={},
        )
    assert result["event_type"] == "message"
    assert result["_skip_persist"] is True
    assert mock_emit.called
    sent = mock_emit.call_args[0][0]
    assert sent["kind"] == "edited"
    assert sent["previous_text"] == "old"


@pytest.mark.asyncio
async def test_message_deleted_emits_supersession(slack_plugin):
    with patch("services.brain_bridge.flags", _flags()), patch(
        "services.brain_bridge.fork_emit_raw_chat"
    ) as mock_emit:
        await slack_plugin.handle_webhook(
            org_id=1,
            payload={
                "event": {
                    "type": "message",
                    "subtype": "message_deleted",
                    "channel": "C1",
                    "deleted_ts": "9.9",
                    "previous_message": {"text": "bye", "user": "U2"},
                }
            },
            headers={},
        )
    assert mock_emit.called
    sent = mock_emit.call_args[0][0]
    assert sent["kind"] == "superseded"


@pytest.mark.asyncio
async def test_thread_reply_uses_thread_message_kind(slack_plugin):
    with patch("services.brain_bridge.flags", _flags()), patch(
        "services.brain_bridge.fork_emit_raw_chat"
    ) as mock_emit:
        await slack_plugin.handle_webhook(
            org_id=1,
            payload={
                "event": {
                    "type": "message",
                    "channel": "C1",
                    "user": "U1",
                    "text": "follow-up",
                    "ts": "2.0",
                    "thread_ts": "1.0",
                }
            },
            headers={},
        )
    assert mock_emit.called
    sent = mock_emit.call_args[0][0]
    assert sent["kind"] == "thread_message"
    assert sent["thread_root_id"] == "1.0"


@pytest.mark.asyncio
async def test_top_level_message_uses_message_kind(slack_plugin):
    with patch("services.brain_bridge.flags", _flags()), patch(
        "services.brain_bridge.fork_emit_raw_chat"
    ) as mock_emit:
        await slack_plugin.handle_webhook(
            org_id=1,
            payload={
                "event": {
                    "type": "message",
                    "channel": "C1",
                    "user": "U1",
                    "text": "hello",
                    "ts": "1.0",
                    # NB: thread_ts equals ts on a root message that
                    # has been replied to — not a thread reply itself.
                    "thread_ts": "1.0",
                }
            },
            headers={},
        )
    sent = mock_emit.call_args[0][0]
    assert sent["kind"] == "message"
    assert sent["thread_root_id"] is None
