"""Base class for chat plugins (Slack, MS Teams, …).

Defines the generic interface that AI agents and internal services
use to send messages and notifications. Every chat plugin must
implement the abstract methods.

Message formatting
------------------
Callers build provider-agnostic ``ChatMessage`` dataclasses describing
*what* to say.  Each plugin converts them to provider-native payloads
(Slack Block Kit, Teams Adaptive Cards, …) via ``format_message()``.
The ``ChatIntegrationService`` high-level helpers call ``format_message``
automatically so AI agents never touch Block Kit or Adaptive Cards.
"""

from __future__ import annotations

from abc import abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List

from plugins.base import BasePlugin
from plugins.categories import PluginCategory

# ── Message types (provider-agnostic) ────────────────────────────────


class ChatMessageType(Enum):
    """Logical message kind — each maps to a different visual layout."""

    SIMPLE = "simple"
    PR_EVENT = "pr_event"
    SECURITY_ALERT = "security_alert"
    DEPLOYMENT = "deployment"
    ATTACHMENT = "attachment"
    AUTOFIX_RUN = "autofix_run"
    AUTOFIX_TIER2_APPROVAL = "autofix_tier2_approval"


@dataclass
class ChatMessage:
    """Provider-agnostic message payload.

    Build one of these and pass it to ``BaseChatPlugin.format_message()``
    or ``ChatIntegrationService.send_formatted()``.  The plugin converts
    it to the provider's native rich format automatically.
    """

    kind: ChatMessageType
    title: str
    body: str = ""
    severity: str = ""
    fields: Dict[str, str] = field(default_factory=dict)
    actions: List[Dict[str, str]] = field(default_factory=list)
    footer: str = ""
    color: str = ""
    thread_ts: str | None = None


@dataclass
class PREventMessage(ChatMessage):
    """Structured PR event — repo, branch, author, URL, status."""

    kind: ChatMessageType = field(default=ChatMessageType.PR_EVENT, init=False)
    repo: str = ""
    pr_number: int = 0
    pr_url: str = ""
    author: str = ""
    base_branch: str = ""
    head_branch: str = ""
    status: str = ""
    additions: int = 0
    deletions: int = 0


@dataclass
class SecurityAlertMessage(ChatMessage):
    """Security / governance alert with severity and rule context."""

    kind: ChatMessageType = field(default=ChatMessageType.SECURITY_ALERT, init=False)
    rule: str = ""
    repo: str = ""
    user: str = ""
    pr_number: int = 0
    pr_url: str = ""
    trace_url: str = ""
    verdict: str = ""


@dataclass
class DeploymentMessage(ChatMessage):
    """Deployment status notification."""

    kind: ChatMessageType = field(default=ChatMessageType.DEPLOYMENT, init=False)
    environment: str = ""
    version: str = ""
    deploy_url: str = ""
    status: str = ""
    duration: str = ""


@dataclass
class AttachmentMessage(ChatMessage):
    """Message with file-like or document attachment context."""

    kind: ChatMessageType = field(default=ChatMessageType.ATTACHMENT, init=False)
    filename: str = ""
    file_url: str = ""
    file_size: str = ""
    mime_type: str = ""


@dataclass
class AutoFixRunMessage(ChatMessage):
    """AutoFix run completion summary — provider-agnostic.

    The Slack plugin converts this into a Block Kit payload; future providers
    map the same fields to their own native format.  Backend callers never
    reference Slack-specific fields.

    v2 fields (tier1_items / tier2_items / tier3_items / project_name / run_id)
    enable the interactive Block Kit summary-first UI.  When they are non-empty
    the Slack plugin renders the new collapsible-tier view; when empty it falls
    back to the previous flat list so older callers are unaffected.
    """

    kind: ChatMessageType = field(default=ChatMessageType.AUTOFIX_RUN, init=False)
    project_id: int = 0
    total_findings: int = 0
    tier_1: int = 0
    tier_2: int = 0
    tier_3: int = 0
    pull_requests_opened: int = 0
    pull_request_urls: List[str] = field(default_factory=list)
    tier2_pending_count: int = 0
    change_items: List[Dict[str, str]] = field(default_factory=list)
    revert_action: Dict[str, Any] = field(default_factory=dict)
    tier2_approval_action: Dict[str, Any] = field(default_factory=dict)
    merged_count: int = 0
    queued_merge_count: int = 0
    # Per-finding revert items for Tier-1 auto-merged findings (provider-agnostic).
    # Each entry: {finding_id, title, merge_sha, pr_number, branch, run_id, project_id}
    tier1_revert_items: List[Dict[str, Any]] = field(default_factory=list)
    # v2: richer interactive notification fields
    project_name: str = ""
    run_id: str = ""
    generated_at: str = ""
    status: str = "completed"
    # v2: per-tier normalized items used by the interactive Block Kit views
    tier1_items: List[Dict[str, Any]] = field(default_factory=list)
    tier2_items: List[Dict[str, Any]] = field(default_factory=list)
    tier3_items: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class AutoFixTier2ApprovalMessage(ChatMessage):
    """Tier 2 approval prompt with interactive Apply All button."""

    kind: ChatMessageType = field(default=ChatMessageType.AUTOFIX_TIER2_APPROVAL, init=False)
    project_id: int = 0
    run_id: str = ""
    finding_ids: List[str] = field(default_factory=list)
    finding_summaries: List[Dict[str, str]] = field(default_factory=list)


# ── Base class ───────────────────────────────────────────────────────


class BaseChatPlugin(BasePlugin):
    """Shared interface for chat plugins."""

    category = PluginCategory.CHAT

    # ── Formatting ────────────────────────────────────────────────────

    @abstractmethod
    def format_message(self, msg: ChatMessage) -> Dict[str, Any]:
        """Convert a ``ChatMessage`` to a provider-native payload.

        Returns a dict with at least ``text`` (plain fallback) and
        optionally ``blocks`` / ``attachments`` / ``cards`` depending
        on the provider.
        """
        ...

    # ── Transport ─────────────────────────────────────────────────────

    @abstractmethod
    async def send_message(self, org_id: int, channel: str, text: str, **kwargs: Any) -> dict:
        """Send a plain-text (or rich) message to a specific channel."""
        ...

    @abstractmethod
    async def send_notification(
        self,
        org_id: int,
        text: str,
        *,
        channel: str | None = None,
        blocks: list | None = None,
        **kwargs: Any,
    ) -> dict:
        """Send a notification to the org's primary notification channel.

        If ``channel`` is ``None`` the implementation should resolve the
        configured default notification channel from the org's plugin config.
        """
        ...

    @abstractmethod
    async def list_channels(self, org_id: int, **kwargs: Any) -> List[Dict[str, Any]]:
        """List channels visible to the bot / integration."""
        ...

    # ── Convenience (uses format_message + send_message) ──────────────

    async def send_formatted(
        self,
        org_id: int,
        channel: str,
        msg: ChatMessage,
    ) -> dict:
        """Format *msg* for this provider and send it to *channel*."""
        payload = self.format_message(msg)
        return await self.send_message(
            org_id,
            channel,
            payload.get("text", msg.title),
            blocks=payload.get("blocks"),
            thread_ts=msg.thread_ts,
        )

    async def notify_formatted(
        self,
        org_id: int,
        msg: ChatMessage,
        *,
        channel: str | None = None,
    ) -> dict:
        """Format *msg* and send to the notification channel."""
        payload = self.format_message(msg)
        return await self.send_notification(
            org_id,
            payload.get("text", msg.title),
            channel=channel,
            blocks=payload.get("blocks"),
        )
