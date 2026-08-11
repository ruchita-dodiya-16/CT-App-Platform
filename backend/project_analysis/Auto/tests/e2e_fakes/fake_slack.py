"""Capturing chat plugin for E2E tests.

Records all AutoFixRunMessage payloads for assertion without performing
any network I/O. Provider-agnostic — never imports Slack SDK.
"""

from __future__ import annotations

from typing import Any, Dict, List

from plugins.chat.base_chat import (
    AutoFixRunMessage,
    BaseChatPlugin,
    ChatMessage,
)
from plugins.categories import PluginCategory


class CapturingChatPlugin(BaseChatPlugin):
    """In-process chat plugin that captures sent messages for test assertions."""

    category = PluginCategory.CHAT
    name = "capturing"

    def __init__(self) -> None:
        self.sent_messages: list[ChatMessage] = []
        self.sent_raw: list[dict[str, Any]] = []
        self.notifications: list[dict[str, Any]] = []
        self._raise_on_send: Exception | None = None

    # ── Configuration / lifecycle (not used in tests) ────────────────────

    def configure(self, config: dict) -> None:  # type: ignore[override]
        pass

    # ── Formatting ────────────────────────────────────────────────────────

    def format_message(self, msg: ChatMessage) -> Dict[str, Any]:
        return {"text": msg.body or msg.title, "kind": msg.kind.value}

    # ── Transport ────────────────────────────────────────────────────────

    async def send_message(self, org_id: int, channel: str, text: str, **kwargs: Any) -> dict:
        if self._raise_on_send:
            raise self._raise_on_send
        entry = {"org_id": org_id, "channel": channel, "text": text, **kwargs}
        self.sent_raw.append(entry)
        return {"ok": True}

    async def send_notification(
        self,
        org_id: int,
        text: str,
        *,
        channel: str | None = None,
        blocks: list | None = None,
        **kwargs: Any,
    ) -> dict:
        if self._raise_on_send:
            raise self._raise_on_send
        entry = {"org_id": org_id, "text": text, "channel": channel, "blocks": blocks}
        self.notifications.append(entry)
        return {"ok": True}

    async def list_channels(self, org_id: int, **kwargs: Any) -> List[Dict[str, Any]]:
        return []

    # ── AutoFix-specific ─────────────────────────────────────────────────

    async def notify_autofix_run(self, org_id: int, msg: AutoFixRunMessage, **kwargs: Any) -> dict:
        if self._raise_on_send:
            raise self._raise_on_send
        self.sent_messages.append(msg)
        return {"ok": True}

    # ── Assertions ────────────────────────────────────────────────────────

    @property
    def autofix_messages(self) -> list[AutoFixRunMessage]:
        return [m for m in self.sent_messages if isinstance(m, AutoFixRunMessage)]

    def latest_autofix(self) -> AutoFixRunMessage | None:
        msgs = self.autofix_messages
        return msgs[-1] if msgs else None

    def assert_tier_counts(self, *, tier_1: int, tier_2: int, tier_3: int) -> None:
        msg = self.latest_autofix()
        assert msg is not None, "No AutoFixRunMessage received"
        assert msg.tier_1 == tier_1, f"tier_1: expected {tier_1}, got {msg.tier_1}"
        assert msg.tier_2 == tier_2, f"tier_2: expected {tier_2}, got {msg.tier_2}"
        assert msg.tier_3 == tier_3, f"tier_3: expected {tier_3}, got {msg.tier_3}"

    def assert_has_revert_items(self) -> None:
        msg = self.latest_autofix()
        assert msg is not None, "No AutoFixRunMessage received"
        assert msg.tier1_revert_items, "Expected tier1_revert_items to be non-empty"

    def assert_no_revert_items(self) -> None:
        msg = self.latest_autofix()
        assert msg is not None, "No AutoFixRunMessage received"
        assert not msg.tier1_revert_items, "Expected no tier1_revert_items"

    def inject_send_error(self, exc: Exception) -> None:
        self._raise_on_send = exc
