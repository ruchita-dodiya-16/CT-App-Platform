"""Generic Chat Integration Service — the interface AI agents use.

This service provides a provider-agnostic way to:
- Send messages to specific channels
- Send formatted rich messages (PR events, alerts, deployments, AutoFix runs, …)
- Send notifications to the org's configured primary notification channel
- List available channels
- Retrieve the active chat integration for an org

Callers build lightweight ``ChatMessage`` dataclasses and pass them
to the ``send_formatted`` / ``notify_formatted`` helpers.  The service
delegates to the connected provider's ``format_message()`` to produce
native rich payloads (Slack Block Kit, Teams Adaptive Cards, …).

Currently enforces a single chat integration per org. The
``get_chat_plugin`` helper resolves whichever chat plugin is
connected for the given org, so callers never need to know
whether the org uses Slack, Teams, or another provider.

When **no** chat plugin is connected in the DB, Slack can still load from
env when ``SLACK_BOT_TOKEN`` and ``SLACK_DEV_CHANNEL`` are set
(see ``_slack_env_plugin_fallback``).
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional

from plugins.categories import PluginCategory
from plugins.chat.base_chat import (
    AutoFixRunMessage,
    AutoFixTier2ApprovalMessage,
    BaseChatPlugin,
    ChatMessage,
    ChatMessageType,
    DeploymentMessage,
    PREventMessage,
    SecurityAlertMessage,
)

logger = logging.getLogger(__name__)

_NO_CHAT = {
    "ok": False,
    "error": ("No chat integration configured for this organization"),
}


class ChatIntegrationService:
    """Provider-agnostic chat integration used by AI agents and
    internal services.
    """

    # ── Resolution ───────────────────────────────────────────────────

    @staticmethod
    def _is_dev_mode() -> bool:
        """Return True when running in local/dev mode.

        Dev mode can be enabled explicitly with
        ``CHAT_DEV_MODE=true`` or inferred from common environment
        markers.
        """
        explicit = os.getenv("CHAT_DEV_MODE", "").strip().lower()
        if explicit in ("1", "true", "yes", "on"):
            return True

        env_candidates = (
            os.getenv("ENV", ""),
            os.getenv("ENVIRONMENT", ""),
            os.getenv("APP_ENV", ""),
            os.getenv("SENTRY_ENVIRONMENT", ""),
        )
        return any(
            v.strip().lower()
            in (
                "dev",
                "development",
                "local",
            )
            for v in env_candidates
        )

    @staticmethod
    def _get_dev_chat_plugin() -> Optional[BaseChatPlugin]:
        """Resolve chat plugin from env for local/dev fallback.

        Environment variables:
          - ``CHAT_DEV_PLUGIN_ID``: plugin id to use (default: ``slack``)
          - ``CHAT_DEV_MODE``: optional explicit enable switch

        This fallback is only used when no chat integration is
        configured in DB.
        """
        from plugins.registry import PluginRegistry

        if not ChatIntegrationService._is_dev_mode():
            return None

        plugin_id = (os.getenv("CHAT_DEV_PLUGIN_ID") or "slack").strip()
        if not plugin_id:
            return None

        plugin = PluginRegistry.get(plugin_id)
        if isinstance(plugin, BaseChatPlugin):
            logger.info(
                "Using dev chat plugin fallback from env: plugin_id=%s",
                plugin_id,
            )
            return plugin

        logger.warning(
            "CHAT_DEV_PLUGIN_ID=%s is not a registered chat plugin",
            plugin_id,
        )
        return None

    @staticmethod
    def _slack_env_plugin_fallback() -> bool:
        """True when Slack should load from env without DB (token + dev channel)."""
        token = (os.getenv("SLACK_BOT_TOKEN") or "").strip()
        channel = (os.getenv("SLACK_DEV_CHANNEL") or "").strip()
        return bool(token and channel)

    @staticmethod
    def get_chat_plugin(org_id: int) -> Optional[BaseChatPlugin]:
        """Return the connected chat plugin for *org_id*, or ``None``.

        Currently only one chat integration per org is supported.
        If multiple chat plugins are connected (future), this returns the
        first one found.

        Resolution order: **DB-connected integration** → **Slack from env**
        (``SLACK_BOT_TOKEN`` + ``SLACK_DEV_CHANNEL``) → **CHAT_DEV_MODE** plugin fallback.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry

        try:
            with get_db_session() as session:
                repo = PluginConfigRepository(session)
                rows = repo.list_connected(org_id)
                for row in rows:
                    if row.category == PluginCategory.CHAT.value:
                        p = PluginRegistry.get(row.plugin_id)
                        if isinstance(p, BaseChatPlugin):
                            return p
                        if row.plugin_id == "slack":
                            from plugins.chat.slack.plugin import SlackPlugin

                            return SlackPlugin()
        except Exception as exc:
            # Local CLI / demo when DATABASE_URL host is unavailable (e.g. cloud proxy not running)
            logger.warning(
                "get_chat_plugin: database unavailable for org_id=%s (%s); trying env/ dev fallbacks",
                org_id,
                exc,
            )
        if ChatIntegrationService._slack_env_plugin_fallback():
            p = PluginRegistry.get("slack")
            if isinstance(p, BaseChatPlugin):
                logger.info(
                    "Using Slack from env (token + channel); no DB chat plugin for org_id=%s",
                    org_id,
                )
                return p
            from plugins.chat.slack.plugin import SlackPlugin

            logger.info(
                "Using Slack plugin instance from env fallback; registry did not contain slack"
            )
            return SlackPlugin()
        return ChatIntegrationService._get_dev_chat_plugin()

    @staticmethod
    def get_chat_integration_status(org_id: int) -> Dict[str, Any]:
        """Return high-level status of the chat integration for an org."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository
        from plugins.registry import PluginRegistry

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.CHAT.value:
                    p = PluginRegistry.get(row.plugin_id)
                    if not isinstance(p, BaseChatPlugin) and row.plugin_id == "slack":
                        from plugins.chat.slack.plugin import SlackPlugin

                        p = SlackPlugin()
                    if isinstance(p, BaseChatPlugin):
                        return {
                            "configured": True,
                            "source": "database",
                            "plugin_id": row.plugin_id,
                            "display_name": p.display_name,
                            "integration_identifier": (row.integration_identifier),
                            "notification_channel": (row.config or {}).get("notification_channel"),
                            "connected_at": (row.connected_at.isoformat() if row.connected_at else None),
                        }
        dev_plugin = ChatIntegrationService._get_dev_chat_plugin()
        if dev_plugin:
            return {
                "configured": True,
                "source": "env_fallback",
                "plugin_id": dev_plugin.plugin_id,
                "display_name": dev_plugin.display_name,
                "integration_identifier": "dev-env-fallback",
                "notification_channel": os.getenv("SLACK_DEV_CHANNEL"),
                "connected_at": None,
            }
        return {"configured": False, "source": None, "plugin_id": None}

    # ── Raw Messaging (plain text / manual blocks) ───────────────────

    @classmethod
    async def send_message(
        cls,
        org_id: int,
        channel: str,
        text: str,
        *,
        blocks: list | None = None,
        thread_ts: str | None = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Send a plain-text or manually structured message to a channel."""
        p = cls.get_chat_plugin(org_id)
        if not p:
            return dict(_NO_CHAT)
        return await p.send_message(org_id, channel, text, blocks=blocks, thread_ts=thread_ts, **kwargs)

    @classmethod
    async def send_notification(
        cls,
        org_id: int,
        text: str,
        *,
        channel: str | None = None,
        blocks: list | None = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """Send a plain-text notification to the org's primary notification channel."""
        p = cls.get_chat_plugin(org_id)
        if not p:
            return dict(_NO_CHAT)
        return await p.send_notification(org_id, text, channel=channel, blocks=blocks, **kwargs)

    # ── Formatted Messaging (rich, provider-native layouts) ──────────

    @classmethod
    async def send_formatted(
        cls,
        org_id: int,
        channel: str,
        msg: ChatMessage,
    ) -> Dict[str, Any]:
        """Format *msg* with the connected provider and send to *channel*.

        This is the preferred way for AI agents to send rich messages.
        Build a ``ChatMessage`` (or one of its subclasses) and call this.
        """
        p = cls.get_chat_plugin(org_id)
        if not p:
            return dict(_NO_CHAT)
        return await p.send_formatted(org_id, channel, msg)

    @classmethod
    async def notify_formatted(
        cls,
        org_id: int,
        msg: ChatMessage,
        *,
        channel: str | None = None,
    ) -> Dict[str, Any]:
        """Format *msg* and send to the org's notification channel."""
        p = cls.get_chat_plugin(org_id)
        if not p:
            return dict(_NO_CHAT)
        return await p.notify_formatted(org_id, msg, channel=channel)

    # ── Convenience builders (one-liner helpers for AI agents) ───────

    @classmethod
    async def notify_pr_event(
        cls,
        org_id: int,
        *,
        title: str,
        repo: str = "",
        pr_number: int = 0,
        pr_url: str = "",
        author: str = "",
        status: str = "",
        base_branch: str = "",
        head_branch: str = "",
        additions: int = 0,
        deletions: int = 0,
        body: str = "",
        fields: Dict[str, str] | None = None,
        channel: str | None = None,
    ) -> Dict[str, Any]:
        """Build a ``PREventMessage`` and send to the notification channel."""
        msg = PREventMessage(
            title=title,
            repo=repo,
            pr_number=pr_number,
            pr_url=pr_url,
            author=author,
            status=status,
            base_branch=base_branch,
            head_branch=head_branch,
            additions=additions,
            deletions=deletions,
            body=body,
            fields=fields or {},
        )
        return await cls.notify_formatted(org_id, msg, channel=channel)

    @classmethod
    async def notify_security_alert(
        cls,
        org_id: int,
        *,
        title: str,
        severity: str = "",
        rule: str = "",
        repo: str = "",
        user: str = "",
        pr_number: int = 0,
        pr_url: str = "",
        trace_url: str = "",
        verdict: str = "",
        body: str = "",
        fields: Dict[str, str] | None = None,
        channel: str | None = None,
    ) -> Dict[str, Any]:
        """Build a ``SecurityAlertMessage`` and send to the notification channel."""
        msg = SecurityAlertMessage(
            title=title,
            severity=severity,
            rule=rule,
            repo=repo,
            user=user,
            pr_number=pr_number,
            pr_url=pr_url,
            trace_url=trace_url,
            verdict=verdict,
            body=body,
            fields=fields or {},
        )
        return await cls.notify_formatted(org_id, msg, channel=channel)

    @classmethod
    async def notify_deployment(
        cls,
        org_id: int,
        *,
        title: str,
        environment: str = "",
        version: str = "",
        deploy_url: str = "",
        status: str = "",
        duration: str = "",
        body: str = "",
        fields: Dict[str, str] | None = None,
        channel: str | None = None,
    ) -> Dict[str, Any]:
        """Build a ``DeploymentMessage`` and send to the notification channel."""
        msg = DeploymentMessage(
            title=title,
            environment=environment,
            version=version,
            deploy_url=deploy_url,
            status=status,
            duration=duration,
            body=body,
            fields=fields or {},
        )
        return await cls.notify_formatted(org_id, msg, channel=channel)

    @classmethod
    async def notify_autofix_run(
        cls,
        org_id: int,
        *,
        title: str,
        project_id: int = 0,
        total_findings: int = 0,
        tier_1: int = 0,
        tier_2: int = 0,
        tier_3: int = 0,
        pull_requests_opened: int = 0,
        pull_request_urls: List[str] | None = None,
        tier2_pending_count: int = 0,
        body: str = "",
        change_items: List[Dict[str, str]] | None = None,
        fields: Dict[str, str] | None = None,
        revert_action: Dict[str, Any] | None = None,
        tier2_approval_action: Dict[str, Any] | None = None,
        tier1_revert_items: List[Dict[str, Any]] | None = None,
        queued_merge_count: int = 0,
        channel: str | None = None,
        project_name: str | None = None,
        status: str | None = None,
        tier1_items: List[Dict[str, Any]] | None = None,
        tier2_items: List[Dict[str, Any]] | None = None,
        tier3_items: List[Dict[str, Any]] | None = None,
        run_id: str | None = None,
        generated_at: str | None = None,
        **extra: Any,
    ) -> Dict[str, Any]:
        """Build an ``AutoFixRunMessage`` and send to the notification channel."""
        extra_fields = dict(fields or {})
        if project_name and "Project" not in extra_fields:
            extra_fields["Project"] = project_name
        if status and "Status" not in extra_fields:
            extra_fields["Status"] = status
        if run_id and "Run ID" not in extra_fields:
            extra_fields["Run ID"] = run_id
        if generated_at and "Generated at" not in extra_fields:
            extra_fields["Generated at"] = generated_at
        for key, value in extra.items():
            if value is not None:
                label = key.replace("_", " ").title()
                extra_fields.setdefault(label, str(value))
        msg = AutoFixRunMessage(
            title=title,
            body=body,
            fields=extra_fields,
            project_id=project_id,
            total_findings=total_findings,
            tier_1=tier_1,
            tier_2=tier_2,
            tier_3=tier_3,
            pull_requests_opened=pull_requests_opened,
            pull_request_urls=list(pull_request_urls or []),
            tier2_pending_count=tier2_pending_count,
            change_items=list(change_items or []),
            revert_action=dict(revert_action or {}),
            tier2_approval_action=dict(tier2_approval_action or {}),
            tier1_revert_items=list(tier1_revert_items or []),
            queued_merge_count=queued_merge_count,
            project_name=project_name or "",
            run_id=run_id or "",
            generated_at=generated_at or "",
            status=status or "completed",
            tier1_items=list(tier1_items or []),
            tier2_items=list(tier2_items or []),
            tier3_items=list(tier3_items or []),
        )
        return await cls.notify_formatted(org_id, msg, channel=channel)

    @classmethod
    async def notify_autofix_tier2_approval(
        cls,
        org_id: int,
        *,
        project_id: int,
        run_id: str,
        finding_ids: List[str],
        finding_summaries: List[Dict[str, str]] | None = None,
        body: str = "",
        channel: str | None = None,
    ) -> Dict[str, Any]:
        msg = AutoFixTier2ApprovalMessage(
            title=f"Tier 2 AutoFix approval — project #{project_id}",
            body=body,
            project_id=project_id,
            run_id=run_id,
            finding_ids=list(finding_ids),
            finding_summaries=list(finding_summaries or []),
        )
        return await cls.notify_formatted(org_id, msg, channel=channel)

    @classmethod
    async def notify_simple(
        cls,
        org_id: int,
        *,
        title: str,
        body: str = "",
        fields: Dict[str, str] | None = None,
        actions: List[Dict[str, str]] | None = None,
        footer: str = "",
        channel: str | None = None,
    ) -> Dict[str, Any]:
        """Build a simple ``ChatMessage`` and send to the notification channel."""
        msg = ChatMessage(
            kind=ChatMessageType.SIMPLE,
            title=title,
            body=body,
            fields=fields or {},
            actions=actions or [],
            footer=footer,
        )
        return await cls.notify_formatted(org_id, msg, channel=channel)

    # ── Channel Listing ──────────────────────────────────────────────

    @classmethod
    async def list_channels(cls, org_id: int) -> List[Dict[str, Any]]:
        """List channels visible to the org's chat bot."""
        p = cls.get_chat_plugin(org_id)
        if not p:
            return []
        return await p.list_channels(org_id)

    # ── Enforcement ──────────────────────────────────────────────────

    @staticmethod
    def check_single_chat_limit(org_id: int, new_plugin_id: str) -> Optional[str]:
        """Check if connecting ``new_plugin_id`` would exceed the single-chat limit.

        Returns ``None`` if OK, or an error message string if blocked.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            rows = repo.list_connected(org_id)
            for row in rows:
                if row.category == PluginCategory.CHAT.value and row.plugin_id != new_plugin_id:
                    return (
                        f"A chat integration ({row.plugin_id}) is already connected. "
                        "Only one chat integration is allowed at a time. "
                        "Disconnect the existing one before connecting a new one."
                    )
        return None
