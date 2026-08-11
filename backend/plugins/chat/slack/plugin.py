"""Slack chat plugin — OAuth V2 workspace install + Events API.

Allows workspace admins to install the CognitivTrust Slack app into
their workspace via OAuth V2 (no Marketplace listing required).
Once installed the platform receives a bot token scoped to the
workspace, can listen for Events API webhooks, and provides a
generic interface for AI agents to send messages / notifications.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlencode

import httpx

from core.config import get_settings
from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.chat.base_chat import (
    AttachmentMessage,
    AutoFixRunMessage,
    BaseChatPlugin,
    ChatMessage,
    ChatMessageType,
    DeploymentMessage,
    PREventMessage,
    SecurityAlertMessage,
)

logger = logging.getLogger(__name__)

SLACK_API = "https://slack.com/api"
SLACK_OAUTH_AUTHORIZE = "https://slack.com/oauth/v2/authorize"
SLACK_OAUTH_ACCESS = "https://slack.com/api/oauth.v2.access"

# ─────────────────────────────────────────────────────────────
# TEMPORARY TESTING MODE
# Set SLACK_DEV_MODE=true and SLACK_BOT_TOKEN=xoxb-... in .env
# to bypass OAuth DB lookup for local/dev message testing.
# DO NOT use in production. Remove when OAuth flow is validated.
# ─────────────────────────────────────────────────────────────
import os as _os


def _get_dev_token() -> str | None:
    """Return bot token from env when DB has no stored token.

    Allowed when ``SLACK_DEV_MODE`` is set, or when ``SLACK_BOT_TOKEN`` and
    ``SLACK_DEV_CHANNEL`` are both set (matches :meth:`ChatIntegrationService._slack_env_plugin_fallback`).
    """
    tok = (_os.getenv("SLACK_BOT_TOKEN") or "").strip()
    if not tok:
        return None
    if _os.getenv("SLACK_DEV_MODE", "").lower() in ("1", "true", "yes"):
        return tok
    ch = (_os.getenv("SLACK_DEV_CHANNEL") or "").strip()
    if ch:
        return tok
    return None


def _dev_org_id() -> int | None:
    """[TEMPORARY] Return a fallback org_id for dev mode webhook testing."""
    raw = _os.getenv("SLACK_DEV_ORG_ID", "")
    return int(raw) if raw.isdigit() else None


def _dev_channel() -> str | None:
    """Fallback channel from ``SLACK_DEV_CHANNEL``."""
    ch = (_os.getenv("SLACK_DEV_CHANNEL") or "").strip()
    return ch or None


_SEVERITY_EMOJI = {
    "critical": ":rotating_light:",
    "high": ":red_circle:",
    "medium": ":large_orange_circle:",
    "low": ":large_yellow_circle:",
    "info": ":information_source:",
}

_STATUS_EMOJI = {
    "opened": ":git-pull-request:",
    "merged": ":merged:",
    "closed": ":no_entry_sign:",
    "approved": ":white_check_mark:",
    "changes_requested": ":warning:",
    "success": ":white_check_mark:",
    "failure": ":x:",
    "in_progress": ":hourglass_flowing_sand:",
    "pending": ":hourglass:",
}


def _emoji_for(mapping: dict, key: str, default: str = "") -> str:
    return mapping.get(key.lower(), default) if key else default


def _severity_color(severity: str) -> str:
    return (
        {
            "critical": "#D32F2F",
            "high": "#F44336",
            "medium": "#FF9800",
            "low": "#FFC107",
            "info": "#2196F3",
        }.get(severity.lower(), "#808080")
        if severity
        else "#808080"
    )


class SlackPlugin(BaseChatPlugin):
    plugin_id = "slack"
    display_name = "Slack"
    category = PluginCategory.CHAT
    icon_url = "/static/plugin-icons/slack.svg"
    color = "#4A154B"
    description = "Team notifications and security alerts via Slack"
    capabilities: Set[PluginCapability] = {
        PluginCapability.OAUTH,
        PluginCapability.WEBHOOKS,
        PluginCapability.SEND_NOTIFICATIONS,
        PluginCapability.RECEIVE_EVENTS,
        PluginCapability.READ_CONVERSATIONS,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.BOT_TOKEN,
        supports_refresh=True,
        ttl_seconds=43200,
        validate_interval=3600,
    )
    config_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "notification_channel": {
                "type": "string",
                "description": "Primary channel for platform notifications (e.g. #security-alerts)",
            },
        },
    }

    # ── Message Formatting (Block Kit) ──────────────────────────────

    def format_message(self, msg: ChatMessage) -> Dict[str, Any]:
        """Convert a ``ChatMessage`` to Slack Block Kit payload."""
        formatters = {
            ChatMessageType.SIMPLE: self._fmt_simple,
            ChatMessageType.PR_EVENT: self._fmt_pr_event,
            ChatMessageType.SECURITY_ALERT: self._fmt_security_alert,
            ChatMessageType.DEPLOYMENT: self._fmt_deployment,
            ChatMessageType.ATTACHMENT: self._fmt_attachment,
            ChatMessageType.AUTOFIX_RUN: self._fmt_autofix_run,
        }
        formatter = formatters.get(msg.kind, self._fmt_simple)
        return formatter(msg)

    @staticmethod
    def _fmt_simple(msg: ChatMessage) -> Dict[str, Any]:
        blocks: list = []
        if msg.title:
            blocks.append(
                {
                    "type": "header",
                    "text": {"type": "plain_text", "text": msg.title[:150], "emoji": True},
                }
            )
        if msg.body:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": msg.body},
                }
            )
        if msg.fields:
            field_elements = [{"type": "mrkdwn", "text": f"*{k}*\n{v}"} for k, v in msg.fields.items()]
            for i in range(0, len(field_elements), 10):
                blocks.append({"type": "section", "fields": field_elements[i : i + 10]})
        if msg.actions:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": a.get("label", "Link")},
                            "url": a["url"],
                            **({"style": a["style"]} if "style" in a else {}),
                        }
                        for a in msg.actions
                        if "url" in a
                    ],
                }
            )
        if msg.footer:
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": msg.footer},
                    ],
                }
            )
        fallback = msg.title
        if msg.body:
            fallback += f"\n{msg.body}"
        return {"text": fallback, "blocks": blocks}

    @staticmethod
    def _fmt_pr_event(msg: ChatMessage) -> Dict[str, Any]:
        pr: PREventMessage = msg  # type: ignore[assignment]

        # Title emoji: ✅ for approved/merged only, nothing for others
        status_lower = (pr.status or "").lower()
        title_emoji = "✅ " if status_lower in ("approved", "merged") else ""

        # PR link — inline in title line
        pr_link = (
            f"<{pr.pr_url}|PR #{pr.pr_number}>"
            if pr.pr_url and pr.pr_number
            else (f"PR #{pr.pr_number}" if pr.pr_number else "")
        )

        # Line 1: title (+ PR link)
        line1 = f"{title_emoji}*{pr.title}*"
        if pr_link:
            line1 += f"  {pr_link}"

        # Line 2: compact meta — repo · by author · branch · changes
        # No "Repo:", "Author:" labels — just inline values like Jira
        meta: list[str] = []
        if pr.repo:
            meta.append(pr.repo)
        if pr.pr_number and not pr.pr_url:
            meta.append(f"PR #{pr.pr_number}")
        if pr.author:
            meta.append(f"by <https://github.com/{pr.author}|{pr.author}>")
        if pr.head_branch and pr.base_branch:
            meta.append(f"`{pr.head_branch}` → `{pr.base_branch}`")
        elif pr.head_branch:
            meta.append(f"`{pr.head_branch}`")
        if pr.additions or pr.deletions:
            meta.append(f"+{pr.additions or 0} / -{pr.deletions or 0}")

        # Line 3: optional short description
        # Everything collapsed into one section — no block gaps
        text_lines = [line1]
        if meta:
            text_lines.append(" · ".join(meta))
        if pr.body:
            text_lines.append(pr.body[:200])

        blocks: list = [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "\n".join(text_lines)},
            },
        ]

        # One button only
        if pr.pr_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "View PR"},
                            "url": pr.pr_url,
                            "style": "primary",
                        }
                    ],
                }
            )

        # Context: minimal attribution
        ctx_text = pr.footer or "CognitivTrust"
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": ctx_text},
                ],
            }
        )

        fallback = f"PR #{pr.pr_number}: {pr.title}"
        if pr.repo:
            fallback += f" ({pr.repo})"
        return {"text": fallback, "blocks": blocks}

    @staticmethod
    def _fmt_security_alert(msg: ChatMessage) -> Dict[str, Any]:
        alert: SecurityAlertMessage = msg  # type: ignore[assignment]
        sev = (alert.severity or "unknown").lower()
        verdict_lower = (alert.verdict or "").lower()

        # Three severity states, each maps to one leading emoji — nothing more
        _TITLE_EMOJI = {
            "approve": "✅",
            "escalate": "🚨",
            "review": "⚠️",
        }
        title_emoji = _TITLE_EMOJI.get(verdict_lower, "⚠️")

        # Inline action phrase — appended to body, not a separate section
        _VERDICT_LINE = {
            "escalate": "👉 Block merge until resolved.",
            "review": "👉 Review before merging.",
            "approve": "👉 Safe to merge.",
        }
        action_line = _VERDICT_LINE.get(verdict_lower, "👉 Review before merging.")

        # PR reference
        pr_ref = ""
        if alert.pr_number:
            pr_ref = f"<{alert.pr_url}|PR #{alert.pr_number}>" if alert.pr_url else f"PR #{alert.pr_number}"

        # Line 1: emoji + bold title
        line1 = f"{title_emoji} *{alert.title}*"

        # Line 2: compact meta — repo · PR# — no labels, just values
        meta: list[str] = []
        if alert.repo:
            meta.append(alert.repo)
        if pr_ref:
            meta.append(pr_ref)

        # Line 3: findings (1–2 lines, capped)
        # Line 4: action — inline, no separate block
        # All packed into one section — zero block gaps
        text_lines = [line1]
        if meta:
            text_lines.append(" · ".join(meta))
        if alert.body:
            text_lines.append(alert.body[:300])
        text_lines.append(action_line)

        blocks: list = [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": "\n".join(text_lines)},
            },
        ]

        # One button only — View PR
        if alert.pr_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "View PR"},
                            "url": alert.pr_url,
                            "style": "primary",
                        }
                    ],
                }
            )

        # Minimal context footer
        footer = alert.footer or "CognitivTrust Security"
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": footer},
                ],
            }
        )

        sev_color = _severity_color(alert.severity)
        fallback = f"{sev.capitalize()}: {alert.title}"
        return {"text": fallback, "blocks": blocks, "color": sev_color}

    @staticmethod
    def _fmt_deployment(msg: ChatMessage) -> Dict[str, Any]:
        dep: DeploymentMessage = msg  # type: ignore[assignment]
        emoji = _emoji_for(_STATUS_EMOJI, dep.status, ":rocket:")
        title = f"{emoji}  Deployment: {dep.title}"

        blocks: list = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": title[:150], "emoji": True},
            },
        ]

        detail_fields = []
        if dep.environment:
            detail_fields.append({"type": "mrkdwn", "text": f"*Environment*\n{dep.environment}"})
        if dep.version:
            detail_fields.append({"type": "mrkdwn", "text": f"*Version*\n`{dep.version}`"})
        if dep.status:
            detail_fields.append({"type": "mrkdwn", "text": f"*Status*\n{dep.status}"})
        if dep.duration:
            detail_fields.append({"type": "mrkdwn", "text": f"*Duration*\n{dep.duration}"})
        if dep.fields:
            detail_fields.extend({"type": "mrkdwn", "text": f"*{k}*\n{v}"} for k, v in dep.fields.items())
        if detail_fields:
            blocks.append({"type": "section", "fields": detail_fields[:10]})

        if dep.body:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": dep.body[:3000]},
                }
            )

        if dep.deploy_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "View Deployment"},
                            "url": dep.deploy_url,
                            "style": "primary",
                        }
                    ],
                }
            )

        footer = dep.footer or "CognitivTrust Deployment"
        blocks.append(
            {
                "type": "context",
                "elements": [
                    {"type": "mrkdwn", "text": footer},
                ],
            }
        )

        fallback = f"Deployment {dep.status}: {dep.title} ({dep.environment})"
        return {"text": fallback, "blocks": blocks}

    @staticmethod
    def _fmt_attachment(msg: ChatMessage) -> Dict[str, Any]:
        att: AttachmentMessage = msg  # type: ignore[assignment]
        title = att.title or att.filename or "Attachment"

        blocks: list = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f":paperclip:  {title}"[:150], "emoji": True},
            },
        ]

        detail_fields = []
        if att.filename:
            detail_fields.append({"type": "mrkdwn", "text": f"*File*\n`{att.filename}`"})
        if att.mime_type:
            detail_fields.append({"type": "mrkdwn", "text": f"*Type*\n{att.mime_type}"})
        if att.file_size:
            detail_fields.append({"type": "mrkdwn", "text": f"*Size*\n{att.file_size}"})
        if att.fields:
            detail_fields.extend({"type": "mrkdwn", "text": f"*{k}*\n{v}"} for k, v in att.fields.items())
        if detail_fields:
            blocks.append({"type": "section", "fields": detail_fields[:10]})

        if att.body:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": att.body[:3000]},
                }
            )

        if att.file_url:
            blocks.append(
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Download"},
                            "url": att.file_url,
                        }
                    ],
                }
            )

        footer = att.footer or ""
        if footer:
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": footer},
                    ],
                }
            )

        fallback = f"Attachment: {att.filename or att.title}"
        return {"text": fallback, "blocks": blocks}

    @staticmethod
    def _fmt_autofix_run(msg: ChatMessage) -> Dict[str, Any]:
        run: AutoFixRunMessage = msg  # type: ignore[assignment]
        # v2: use interactive summary view when enriched tier items are present
        if getattr(run, "tier1_items", None) or getattr(run, "tier2_items", None) or getattr(run, "tier3_items", None):
            return SlackPlugin._fmt_autofix_summary_view(run)

        # ── Legacy flat view (backward compat for old payloads) ───────
        title_text = run.title if run.title.startswith("AutoFix") else f"AutoFix: {run.title}"
        header_text = f"\U0001f527  {title_text}"[:150]

        blocks: list = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": header_text, "emoji": True},
            },
        ]

        stat_fields: list[dict] = [
            {"type": "mrkdwn", "text": f"*Project*\n`#{run.project_id}`"},
            {"type": "mrkdwn", "text": f"*Findings*\n{run.total_findings}"},
            {
                "type": "mrkdwn",
                "text": f"*Tiers*\nT1: {run.tier_1} \u00b7 T2: {run.tier_2} \u00b7 T3: {run.tier_3}",
            },
            {"type": "mrkdwn", "text": f"*PRs opened*\n{run.pull_requests_opened}"},
        ]
        if run.tier2_pending_count:
            stat_fields.append(
                {
                    "type": "mrkdwn",
                    "text": f"*Tier 2 pending review*\n{run.tier2_pending_count}",
                }
            )
        blocks.append({"type": "section", "fields": stat_fields[:10]})

        if run.body:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": run.body[:3000]},
                }
            )

        if run.fields:
            extra = [
                {"type": "mrkdwn", "text": f"*{k}*\n{v}"}
                for k, v in list(run.fields.items())[: max(0, 10 - len(stat_fields))]
            ]
            if extra:
                blocks.append({"type": "section", "fields": extra[:10]})

        if run.change_items:
            lines: list[str] = ["*Changes*"]
            for row in run.change_items[:25]:
                t = (row.get("title") or "").strip()
                tier = (row.get("tier") or "").strip()
                fp = (row.get("file") or "").strip()
                ds = (row.get("diff_stats") or "").strip()
                pr_u = (row.get("pr_url") or "").strip()
                bits = [t] if t else []
                if tier:
                    bits.append(f"`{tier}`")
                if fp:
                    bits.append(f"`{fp}`")
                if ds:
                    bits.append(ds)
                line = " \u00b7 ".join(bits) if bits else "(entry)"
                if pr_u:
                    line += f" \u2014 <{pr_u}|PR>"
                lines.append(f"\u2022 {line}")
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "\n".join(lines)[:3000]},
                }
            )

        pr_urls = [u for u in (run.pull_request_urls or []) if isinstance(u, str) and u.strip()]
        if pr_urls:
            buttons = []
            for i, url in enumerate(pr_urls[:5]):
                btn: Dict[str, Any] = {
                    "type": "button",
                    "text": {"type": "plain_text", "text": f"PR {i + 1}"},
                    "url": url.strip(),
                }
                if i == 0:
                    btn["style"] = "primary"
                buttons.append(btn)
            if buttons:
                blocks.append({"type": "actions", "elements": buttons})

        # Tier-1 Revert buttons — one per auto-merged finding (max 5 per block).
        tier1_reverts = getattr(run, "tier1_revert_items", None) or []
        revert_action = getattr(run, "revert_action", None) or {}
        if tier1_reverts:
            import json as _json

            revert_buttons: list[Dict[str, Any]] = []
            for item in tier1_reverts[:5]:
                fid = item.get("finding_id", "")
                f_title = (item.get("title") or fid or "fix")[:30]
                action_value = _json.dumps(
                    {
                        "finding_id": fid,
                        "merge_sha": item.get("merge_sha", ""),
                        "pr_number": item.get("pr_number"),
                        "branch": item.get("branch", ""),
                        "run_id": item.get("run_id", ""),
                        "project_id": item.get("project_id", ""),
                    },
                    separators=(",", ":"),
                )
                revert_buttons.append(
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": f"Revert: {f_title}", "emoji": False},
                        "style": "danger",
                        "action_id": "autofix_revert",
                        "value": action_value,
                        "confirm": {
                            "title": {"type": "plain_text", "text": "Revert this fix?"},
                            "text": {
                                "type": "mrkdwn",
                                "text": (
                                    f"Revert the auto-merged fix for *{f_title}*? "
                                    "This will open a revert PR and block re-merging."
                                ),
                            },
                            "confirm": {"type": "plain_text", "text": "Yes, revert"},
                            "deny": {"type": "plain_text", "text": "Cancel"},
                        },
                    }
                )
            if revert_action:
                # "Revert All" button when a bulk revert action is available.
                all_value = _json.dumps(revert_action, separators=(",", ":"))[:2000]
                revert_buttons.append(
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "Revert All", "emoji": False},
                        "style": "danger",
                        "action_id": "autofix_revert_all",
                        "value": all_value,
                        "confirm": {
                            "title": {"type": "plain_text", "text": "Revert all fixes?"},
                            "text": {
                                "type": "mrkdwn",
                                "text": "This will open revert PRs for *all* auto-merged findings in this run.",
                            },
                            "confirm": {"type": "plain_text", "text": "Yes, revert all"},
                            "deny": {"type": "plain_text", "text": "Cancel"},
                        },
                    }
                )
            if revert_buttons:
                blocks.append({"type": "actions", "elements": revert_buttons[:5]})

        footer = run.footer or "CognitivTrust AutoFix"
        blocks.append(
            {
                "type": "context",
                "elements": [{"type": "mrkdwn", "text": footer}],
            }
        )

        fallback = f"AutoFix project #{run.project_id}: {run.title}"
        return {"text": fallback, "blocks": blocks}

    # ── OAuth V2 Install Flow ────────────────────────────────────────

    def get_oauth_install_url(self, redirect_uri: str, state: str, org_id: int | None = None) -> str:
        """Build the Slack OAuth V2 authorize URL for workspace installation.

        Requests both bot scopes (``scope``) and user scopes
        (``user_scope``).  The user token is used to invite the bot to
        private channels automatically without requiring workspace members
        to type any slash commands.

        In on-prem mode the BYO ``client_id`` is loaded from the stored
        secret config instead of from the platform environment variables.
        """
        settings = get_settings()
        scopes = (settings.SLACK_BOT_SCOPES or "").strip()
        if not scopes:
            raise ValueError("SLACK_BOT_SCOPES is empty")
        user_scopes = (settings.SLACK_USER_SCOPES or "").strip()

        if settings.is_on_prem:
            if org_id is None:
                raise ValueError("org_id is required for on-prem OAuth install URL")
            byo = self._load_secret_config(org_id)
            client_id = byo.get("client_id")
            if not client_id:
                raise ValueError("BYO client_id not configured for org — complete the credentials step first")
        else:
            client_id = settings.SLACK_CLIENT_ID
            if not client_id:
                raise ValueError("SLACK_CLIENT_ID not configured")

        params: dict = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": scopes,
            "state": state,
        }
        if user_scopes:
            params["user_scope"] = user_scopes
        return f"{SLACK_OAUTH_AUTHORIZE}?{urlencode(params)}"

    async def get_setup_assets(self, org_id: int, params: dict) -> dict:
        """Return the pre-filled Slack App Manifest JSON for on-prem installs.

        Called by GET /v1/plugins/slack/setup-assets. Returns {} in cloud mode.
        """
        settings = get_settings()
        if not settings.is_on_prem:
            return {}
        app_name = params.get("app_name", "CognitivTrust")
        bot_display_name = params.get("bot_display_name", "CognitivTrust Bot")
        redirect_url = f"{settings.BACKEND_URL}/v1/auth/oauth/slack/callback"
        event_url = f"{settings.BACKEND_URL}/v1/plugins/slack/webhooks"
        manifest = {
            "display_information": {
                "name": app_name,
                "description": "AI-powered engineering assistant",
                "background_color": "#1a1a2e",
            },
            "features": {
                "bot_user": {"display_name": bot_display_name, "always_online": True},
                "slash_commands": [
                    {
                        "command": "/ct",
                        "url": event_url,
                        "description": "CognitivTrust commands",
                        "usage_hint": "[command]",
                        "should_escape": False,
                    }
                ],
            },
            "oauth_config": {
                "redirect_urls": [redirect_url],
                "scopes": {
                    "bot": [
                        "channels:history",
                        "channels:read",
                        "chat:write",
                        "commands",
                        "groups:history",
                        "groups:read",
                        "im:history",
                        "im:read",
                        "im:write",
                        "mpim:history",
                        "mpim:read",
                        "users:read",
                        "users:read.email",
                    ]
                },
            },
            "settings": {
                "event_subscriptions": {
                    "request_url": event_url,
                    "bot_events": [
                        "app_mention",
                        "message.channels",
                        "message.groups",
                        "message.im",
                        "message.mpim",
                    ],
                },
                "interactivity": {"is_enabled": True, "request_url": event_url},
                "org_deploy_enabled": False,
                "socket_mode_enabled": False,
                "token_rotation_enabled": False,
            },
        }
        return {
            "manifest": manifest,
            "create_app_url": "https://api.slack.com/apps?new_app=1",
            "redirect_url": redirect_url,
        }

    def _save_byo_credentials(
        self,
        org_id: int,
        client_id: str,
        client_secret: str,
        signing_secret: str,
    ) -> None:
        """Persist BYO Slack credentials from the on-prem wizard credentials step."""
        self._save_secret_config(
            org_id,
            secrets={"client_secret": client_secret, "signing_secret": signing_secret},
            public={"client_id": client_id},
            status="pending",
        )

    async def exchange_oauth_code(self, code: str, redirect_uri: str, org_id: int | None = None) -> Dict[str, Any]:
        """Exchange the temporary authorization code for workspace bot token.

        In on-prem mode the BYO client credentials are loaded from the stored
        secret config. ``org_id`` is required in that case.
        """
        settings = get_settings()
        if settings.is_on_prem:
            if org_id is None:
                raise ValueError("org_id is required for on-prem OAuth code exchange")
            byo = self._load_secret_config(org_id)
            client_id = byo.get("client_id")
            client_secret = byo.get("client_secret")
            if not client_id or not client_secret:
                raise ValueError("BYO client_id / client_secret not configured — complete the credentials step first")
        else:
            client_id = settings.SLACK_CLIENT_ID
            client_secret = settings.SLACK_CLIENT_SECRET

        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                SLACK_OAUTH_ACCESS,
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
            )
        data = resp.json()
        if not data.get("ok"):
            raise ValueError(f"Slack OAuth error: {data.get('error', 'unknown')}")
        return data

    # ── Core Lifecycle ───────────────────────────────────────────────

    async def connect(self, org_id: int, config: dict, *, user: dict | None = None) -> dict:
        """Connect Slack for an org.

        Accepts either:
        - ``{"bot_token": "xoxb-..."}``  (manual token)
        - ``{"access_token": "xoxb-..."}`` (from OAuth exchange)
        - ``{"oauth_code": "...", "redirect_uri": "..."}`` (complete OAuth inline)
        - On-prem only: ``{"step": "credentials", "client_id": ..., "client_secret": ..., "signing_secret": ...}``
        - On-prem only: ``{"step": "install"}`` — OAuth flow completes via callback
        """
        if get_settings().is_on_prem:
            step = config.get("step", "credentials")
            if step == "credentials":
                client_id = config.get("client_id")
                client_secret = config.get("client_secret")
                signing_secret = config.get("signing_secret")
                if not all([client_id, client_secret, signing_secret]):
                    raise ValueError("client_id, client_secret, and signing_secret are required")
                self._save_byo_credentials(org_id, client_id, client_secret, signing_secret)
                return {"status": "pending", "message": "Credentials saved. Proceed to install step."}
            # step == "install": OAuth flow runs via get_oauth_install_url → callback
            return {"status": "pending", "message": "Use the OAuth install URL to complete setup."}

        bot_token = config.get("bot_token") or config.get("access_token")
        oauth_code = config.get("oauth_code")

        if oauth_code:
            redirect_uri = config.get("redirect_uri", "")
            token_data = await self.exchange_oauth_code(oauth_code, redirect_uri)
            bot_token = token_data.get("access_token", "")
            team_info = token_data.get("team", {})
            bot_user_id = token_data.get("bot_user_id", "")

            authed_user = token_data.get("authed_user", {}) or {}
            provider_info = {
                "team_id": team_info.get("id", ""),
                "team_name": team_info.get("name", ""),
                "bot_user_id": bot_user_id,
                "app_id": token_data.get("app_id", ""),
                "scope": token_data.get("scope", ""),
                "token_type": token_data.get("token_type", "bot"),
                "authed_user": authed_user,
                # Installer's user token (xoxp-) — used to invite the bot to
                # private channels via conversations.invite.  Only present
                # when user_scope was requested in the OAuth URL.
                "installer_user_id": authed_user.get("id", ""),
                "installer_user_token": authed_user.get("access_token", ""),
            }

            # Preserve any previously-configured notification_channel on reinstall.
            existing_channel = self._get_notification_channel(org_id) or ""
            notification_channel = config.get("notification_channel") or existing_channel

            db_result = self.persist_connection(
                org_id,
                access_token=bot_token,
                token_scope=token_data.get("scope", ""),
                integration_identifier=team_info.get("name") or team_info.get("id", ""),
                config={"notification_channel": notification_channel},
                provider_data=provider_info,
                connected_by=user["id"] if user else None,
            )
            return {"status": "connected", "plugin_id": self.plugin_id, **db_result}

        if not bot_token:
            return {"status": "error", "error": "No bot_token, access_token, or oauth_code provided"}

        valid = await self.validate_credential(org_id, bot_token)
        if not valid:
            return {"status": "error", "error": "Invalid Slack bot token"}

        identifier = ""
        provider_info: dict = {}
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"{SLACK_API}/auth.test",
                    headers={"Authorization": f"Bearer {bot_token}"},
                )
                data = resp.json()
                identifier = data.get("team", "") or data.get("team_id", "")
                provider_info = data
        except Exception as exc:
            logger.warning(
                "Slack auth.test failed during connect for org %s: %s",
                org_id,
                exc,
            )

        # Preserve any previously-configured notification_channel on reconnect.
        existing_channel = self._get_notification_channel(org_id) or ""
        notification_channel = config.get("notification_channel") or config.get("channel") or existing_channel

        db_result = self.persist_connection(
            org_id,
            access_token=bot_token,
            integration_identifier=identifier,
            config={"notification_channel": notification_channel},
            provider_data=provider_info,
            connected_by=user["id"] if user else None,
        )
        return {"status": "connected", "plugin_id": self.plugin_id, **db_result}

    async def disconnect(self, org_id: int) -> None:
        """Revoke the bot token on Slack, then mark disconnected in the DB.

        Calling ``auth.revoke`` immediately invalidates the token and removes
        the app's access from the workspace.  We always persist the
        disconnection regardless of whether the revoke call succeeds so that a
        broken / already-revoked token never blocks the user from
        disconnecting.
        """
        token = self.get_stored_token(org_id)
        if token:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.post(
                        f"{SLACK_API}/auth.revoke",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    data = resp.json()
                    if data.get("ok"):
                        logger.info(
                            "Slack token revoked — app uninstalled from workspace. org_id=%s",
                            org_id,
                        )
                    else:
                        logger.warning(
                            "Slack auth.revoke returned not-ok (token may already be invalid). org_id=%s error=%s",
                            org_id,
                            data.get("error"),
                        )
            except Exception as exc:
                logger.warning(
                    "Failed to revoke Slack token for org_id=%s: %s — proceeding with local disconnection.",
                    org_id,
                    exc,
                )
        self.persist_disconnection(org_id)

    async def health_check(self, org_id: int) -> dict:
        token = self.get_stored_token(org_id)
        if token:
            valid = await self.validate_credential(org_id, token)
            return {"healthy": valid, "plugin_id": self.plugin_id}
        return {"healthy": False, "plugin_id": self.plugin_id, "error": "no_token"}

    # ── Messaging ────────────────────────────────────────────────────

    async def send_message(self, org_id: int, channel: str, text: str, **kwargs: Any) -> dict:
        """Send a message to a Slack channel.

        Falls back through: explicit bot_token kwarg → stored org token
        → [TEMPORARY] SLACK_BOT_TOKEN dev env var → webhook_url.
        Supports Block Kit via ``blocks`` kwarg.
        """
        # [TEMPORARY] Dev mode fallback — see _get_dev_token() above.
        # Production flow always uses stored org token from DB.
        bot_token = kwargs.get("bot_token") or self.get_stored_token(org_id) or _get_dev_token()
        blocks = kwargs.get("blocks")

        if bot_token:
            payload: dict = {"channel": channel, "text": text}
            if blocks:
                payload["blocks"] = blocks
            thread_ts = kwargs.get("thread_ts")
            if thread_ts:
                payload["thread_ts"] = thread_ts

            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"{SLACK_API}/chat.postMessage",
                    headers={"Authorization": f"Bearer {bot_token}"},
                    json=payload,
                )
                data = resp.json()
                if not data.get("ok"):
                    logger.warning("Slack chat.postMessage failed: %s", data.get("error"))
                return data

        webhook_url = kwargs.get("webhook_url")
        if webhook_url:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(webhook_url, json={"text": text})
                return {"ok": resp.status_code == 200}

        return {"ok": False, "error": "No bot_token or webhook_url available"}

    async def update_message(
        self,
        org_id: int,
        channel: str,
        ts: str,
        blocks: list,
        text: str = "",
    ) -> dict:
        """Replace an existing Slack message in-place via ``chat.update``.

        Used by the interactive tier navigation to swap the summary view with a
        tier detail view (and back) without posting new messages.
        """
        bot_token = self.get_stored_token(org_id) or _get_dev_token()
        if not bot_token:
            return {"ok": False, "error": "no_token"}
        payload: dict = {"channel": channel, "ts": ts, "blocks": blocks}
        if text:
            payload["text"] = text
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{SLACK_API}/chat.update",
                headers={"Authorization": f"Bearer {bot_token}"},
                json=payload,
            )
            data = resp.json()
            if not data.get("ok"):
                logger.warning("Slack chat.update failed: %s", data.get("error"))
            return data

    async def send_notification(
        self,
        org_id: int,
        text: str,
        *,
        channel: str | None = None,
        blocks: list | None = None,
        **kwargs: Any,
    ) -> dict:
        """Send a notification to the configured notification channel.

        If ``channel`` is not specified, uses the org's configured
        ``notification_channel``.
        """
        if not channel:
            channel = self._get_notification_channel(org_id)
        if not channel:
            return {"ok": False, "error": "No notification channel configured"}
        return await self.send_message(org_id, channel, text, blocks=blocks, **kwargs)

    def _get_notification_channel(self, org_id: int) -> str | None:
        """Resolve primary notification channel: **DB (UI integration) first**, then env.

        OAuth-connected Slack stores ``notification_channel`` (channel ID, e.g. ``C…``) on the
        plugin config — that must win over ``SLACK_DEV_CHANNEL`` so local .env
        does not override the channel picked in Settings.
        """
        try:
            from database.db import get_db_session
            from database.repositories.plugin_repo import PluginConfigRepository

            with get_db_session() as session:
                repo = PluginConfigRepository(session)
                row = repo.get_for_org(org_id, self.plugin_id)
                if row and row.config:
                    db_ch = (row.config.get("notification_channel") or "").strip()
                    if db_ch:
                        return db_ch
        except Exception:
            logger.debug(
                "Slack notification_channel lookup failed for org_id=%s; trying env fallback",
                org_id,
                exc_info=True,
            )
        dev_ch = _dev_channel()
        if dev_ch:
            return dev_ch
        return None

    # ── Channel Listing ──────────────────────────────────────────────

    async def list_channels(self, org_id: int, **kwargs: Any) -> List[Dict[str, Any]]:
        """List public and private channels the bot has access to."""
        bot_token = kwargs.get("bot_token") or self.get_stored_token(org_id) or _get_dev_token()
        if not bot_token:
            return []

        channels: list = []
        cursor = None
        async with httpx.AsyncClient(timeout=15) as client:
            for _ in range(10):  # pagination safety limit
                params: dict = {"types": "public_channel,private_channel", "limit": 200}
                if cursor:
                    params["cursor"] = cursor
                resp = await client.get(
                    f"{SLACK_API}/conversations.list",
                    headers={"Authorization": f"Bearer {bot_token}"},
                    params=params,
                )
                data = resp.json()
                if not data.get("ok"):
                    logger.warning("Slack conversations.list error: %s", data.get("error"))
                    break
                for ch in data.get("channels", []):
                    channels.append(
                        {
                            "id": ch["id"],
                            "name": ch.get("name", ""),
                            "is_private": ch.get("is_private", False),
                            "is_member": ch.get("is_member", False),
                            "num_members": ch.get("num_members", 0),
                            "topic": (ch.get("topic") or {}).get("value", ""),
                            "purpose": (ch.get("purpose") or {}).get("value", ""),
                        }
                    )
                cursor = (data.get("response_metadata") or {}).get("next_cursor")
                if not cursor:
                    break
        return channels

    # ── Webhook Handling (Events API) ────────────────────────────────

    def is_global_webhook_event(self, payload: dict) -> bool:
        """url_verification from Slack happens globally before org resolution is possible."""
        return payload.get("type") == "url_verification"

    def resolve_org_id(self, payload: dict, headers: dict) -> Optional[int]:
        """Resolve the org_id from the Slack team_id.

        Handles both Events API format (``team_id`` top-level) and
        block_actions/interactivity format (``team.id`` nested).
        """
        team_id = payload.get("team_id")
        if not team_id:
            # block_actions payload: team info is nested under "team"
            team_id = (payload.get("team") or {}).get("id")
        if not team_id:
            # Maybe it's buried in 'event.team' or 'enterprise_id' depending on the payload
            team_id = payload.get("event", {}).get("team")

        if not team_id:
            # Dev mode only: no team_id in payload → fall back to SLACK_DEV_ORG_ID.
            fallback = _dev_org_id()
            if fallback:
                logger.debug(
                    "[DEV MODE] resolve_org_id: no team_id in payload, falling back to SLACK_DEV_ORG_ID=%s",
                    fallback,
                )
            return fallback

        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            # Find the CONNECTED org whose provider_data.team_id matches.
            # get_by_provider_data filters on status='connected' so disconnected
            # workspaces are never returned.
            row = repo.get_by_provider_data(self.plugin_id, "team_id", team_id)
            if row:
                return row.org_id

        # No connected org found for this team_id — dev mode fallback only.
        fallback = _dev_org_id()
        if fallback:
            logger.debug(
                "[DEV MODE] resolve_org_id: team_id=%s not matched in DB, falling back to SLACK_DEV_ORG_ID=%s",
                team_id,
                fallback,
            )
        else:
            logger.warning(
                "resolve_org_id: team_id=%s has no connected org — webhook ignored",
                team_id,
            )
        return fallback

    async def handle_webhook(self, org_id: Optional[int], payload: dict, headers: dict) -> dict:
        """Process an inbound Slack Events API payload.

        Signature verification is performed by the route layer
        (``_verify_webhook_signature``) before this method is called.
        URL-verification challenges are handled here directly so they can
        bypass org resolution (Slack sends them before the app is connected).
        """
        if payload.get("type") == "url_verification":
            logger.info("Slack url_verification challenge received")
            return {
                "challenge": payload.get("challenge"),
                "_skip_persist": True,
            }

        if payload.get("type") == "block_actions":
            return await self._dispatch_block_actions(org_id, payload)

        event = payload.get("event", {})
        event_type = event.get("type", payload.get("type", "unknown"))
        subtype = event.get("subtype") or ""

        # Ignore bot echoes and non-message lifecycle events.
        if subtype in (
            "bot_message",
            "message_changed",
            "message_deleted",
            "channel_join",
            "channel_leave",
        ):
            return {"status": "ignored", "event_type": event_type, "_skip_persist": True}

        channel = event.get("channel") or ""
        ts = event.get("ts") or event.get("event_ts") or ""
        text = event.get("text") or ""

        logger.debug("Slack event received: type=%s org=%s", event_type, org_id)

        if org_id and event_type == "message" and text:
            try:
                from services.brain_bridge import fork_emit_raw_chat

                fork_emit_raw_chat(
                    {
                        "kind": "message",
                        "org_id": org_id,
                        "channel": channel,
                        "user": event.get("user") or "",
                        "text": text,
                        "ts": ts,
                        "thread_ts": event.get("thread_ts"),
                        "event_time": ts,
                    }
                )
            except Exception as exc:
                logger.debug("brain_bridge.chat_emit_failed: %s", exc)

        return {
            "status": "processed",
            "source": self.plugin_id,
            "category": "message",
            "event_type": event_type,
            "external_id": f"{channel}:{ts}" if channel and ts else ts or "unknown",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "metadata": {
                "channel": channel,
                "user": event.get("user"),
                "text": text,
                "thread_ts": event.get("thread_ts"),
                "team_id": payload.get("team_id"),
                "event_type": event_type,
            },
        }

    # ── Slash command dispatch (plan §4.6 §J.8) ───────────────────────
    async def _handle_slash_command(self, *, org_id: int, payload: dict) -> dict:
        """Route a Slack slash command to its handler + render the response.

        Slack expects:
          - HTTP 200 with JSON body ``{"response_type": "...", "text": "...",
            "blocks": [...]}``.
          - ``ephemeral`` for usage / errors so noise doesn't leak to the
            channel; ``in_channel`` for substantive answers.

        We return ``_skip_persist=True`` so the route doesn't enqueue a
        WebhookEvent for every slash command (they're synchronous Q&A,
        not durable events).
        """
        command = payload.get("command") or ""
        args = (payload.get("text") or "").strip()
        channel = payload.get("channel_id") or ""
        thread_id = payload.get("thread_ts")

        if command == "/ask-brain":
            return await self._slack_response(
                response_type="in_channel",
                text=await self._brain_ask_handler(
                    org_id=org_id,
                    args=args,
                    channel=channel,
                    thread_id=thread_id,
                ),
            )

        return await self._slack_response(
            response_type="ephemeral",
            text=f"Unknown command: `{command}`",
        )

    @staticmethod
    async def _slack_response(*, response_type: str, text: str) -> dict:
        """Slack-shaped slash-command HTTP response."""
        blocks = [{"type": "section", "text": {"type": "mrkdwn", "text": text[:2900]}}]
        return {
            "response_type": response_type,
            "text": text[:2900],
            "blocks": blocks,
            "_skip_persist": True,
        }

    def _channel_allowed(self, org_id: int, channel_id: str) -> bool:
        """Honour the per-org channel allow/deny list (plan §4.6)."""
        try:
            from services.org_slack_channels_service import (
                OrgSlackChannelService,
            )
        except Exception:
            return True
        try:
            return OrgSlackChannelService.is_allowed(org_id=org_id, channel_id=channel_id)
        except Exception:
            return True

    def _emit_reaction(self, org_id: int, event: dict) -> None:
        """Translate a ``reaction_added`` event to a FeedbackAtom."""
        try:
            from services.brain_bridge import flags as _brain_flags
        except Exception:
            return
        if not getattr(_brain_flags, "slack_reactions", False):
            return
        try:
            from learning.feedback.slack_reactions import emit_slack_reaction  # type: ignore
        except Exception:
            logger.debug("emit_slack_reaction import failed", exc_info=True)
            return
        item = event.get("item") or {}
        try:
            import asyncio

            coro = emit_slack_reaction(
                org_id=org_id,
                actor=str(event.get("user") or "slack"),
                reaction=str(event.get("reaction") or ""),
                atom_id=item.get("ts"),
                change_id=None,
                rationale=None,
                extra={"channel": item.get("channel")},
            )
            asyncio.ensure_future(coro)
        except RuntimeError:
            pass
        except Exception:
            logger.debug("emit_slack_reaction failed", exc_info=True)

    def _emit_supersession(self, org_id: int, event: dict, subtype: str) -> None:
        """Forward edits/deletes so the extractor can supersede stale atoms."""
        try:
            from services.brain_bridge import (
                flags as _brain_flags,
            )
            from services.brain_bridge import (
                fork_emit_raw_chat,
            )
        except Exception:
            return
        if not getattr(_brain_flags, "slack", False):
            return
        previous = event.get("previous_message") or {}
        message = (event.get("message") or {}) if subtype == "message_changed" else {}
        ts = message.get("ts") or previous.get("ts") or event.get("deleted_ts") or event.get("ts")
        try:
            fork_emit_raw_chat(
                {
                    "kind": "superseded" if subtype == "message_deleted" else "edited",
                    "org_id": org_id,
                    "channel": event.get("channel"),
                    "user": (message.get("user") or previous.get("user")),
                    "text": message.get("text") or "",
                    "previous_text": previous.get("text") or "",
                    "ts": ts,
                    "thread_ts": message.get("thread_ts") or previous.get("thread_ts"),
                    "event_time": event.get("event_ts") or ts,
                }
            )
        except Exception:
            logger.debug("supersession emit failed", exc_info=True)

    _SLASH_SUBCOMMANDS: Dict[str, Optional[str]] = {
        "why": "change_why",
        "ownership": "ownership",
        "findings": "findings",
        "similar": "similar",
        "compliance": "compliance",
        "status": None,
        "risks": "findings",
        "who": "ownership",
        "expert": "expert_finder",
        "runbook": "incident_response",
        "why-slow": "incident_response",
        "customer": "org_context",
        "sprint": "org_context",
        "freeze": "ship_now",
        "oncall": "expert_finder",
        "decision": "design_history",
    }

    async def _brain_ask_handler(
        self,
        *,
        org_id: int,
        args: str,
        channel: str | None = None,
        thread_id: str | None = None,
    ) -> str:
        """Thin transport — forward the slash command to POST /v1/brain/ask."""
        if not args:
            return self._slash_help()

        parts = args.split(maxsplit=1)
        sub = parts[0].lower()
        rest = parts[1] if len(parts) > 1 else ""
        if sub == "who" and rest.lower().startswith("owns"):
            rest = rest[4:].strip()
            sub = "who"
        if sub == "why" and rest.lower().startswith("slow"):
            rest = rest[4:].strip()
            sub = "why-slow"

        if sub not in self._SLASH_SUBCOMMANDS:
            question = args
            intent_hint = None
        else:
            question = rest or sub
            intent_hint = self._SLASH_SUBCOMMANDS[sub]

        if sub == "decision" and rest.strip():
            self._fork_emit_meeting_decision(
                org_id=org_id,
                summary=rest.strip(),
                channel=channel,
                thread_id=thread_id,
            )

        return await self._call_brain_ask(
            org_id=org_id,
            question=question,
            intent_hint=intent_hint,
            channel=channel,
            thread_id=thread_id,
        )

    def _slash_help(self) -> str:
        subs = ", ".join(sorted(self._SLASH_SUBCOMMANDS))
        return f"*usage:*\n`/ask-brain <question>`  — free-form ask\n`/ask-brain <sub> <args>` where sub ∈ {{{subs}}}"

    def _fork_emit_meeting_decision(
        self,
        *,
        org_id: int,
        summary: str,
        channel: str | None,
        thread_id: str | None,
    ) -> None:
        """Fork-emit a MeetingDecisionAtom envelope to Brain."""
        try:
            from services.brain_bridge import fork_emit_meeting_decision_atom
        except Exception:
            logger.debug("fork_emit_meeting_decision_atom unavailable", exc_info=True)
            return
        now_iso = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        title = summary[:80]
        source_url = None
        if channel and thread_id:
            source_url = f"slack://channel/{channel}/thread/{thread_id}"
        payload = {
            "org_id": int(org_id),
            "kind": "meeting_decision",
            "event_time": now_iso,
            "captured_at": now_iso,
            "source_system": "slack",
            "channel": channel,
            "thread_root_id": thread_id,
            "payload": {
                "title": title,
                "summary": summary,
                "deciders": [],
                "captured_at": now_iso,
                "source": "slack",
                "source_url": source_url,
                "affected_services": [],
                "affected_files_glob": [],
                "references": [],
            },
        }
        try:
            fork_emit_meeting_decision_atom(payload)
        except Exception:
            logger.debug("fork_emit_meeting_decision_atom failed", exc_info=True)

    async def _call_brain_ask(
        self,
        *,
        org_id: int,
        question: str,
        intent_hint: str | None,
        channel: str | None,
        thread_id: str | None,
    ) -> str:
        """Call the Platform /v1/brain/ask bridge function in-process."""
        try:
            from services.brain_bridge import ask_brain
        except Exception:
            logger.debug("ask_brain bridge import failed", exc_info=True)
            return "Brain is not available right now."
        envelope = await ask_brain(
            org_id=org_id,
            question=question,
            intent_hint=intent_hint,
            context={"channel": channel, "thread_id": thread_id},
            budget_tokens=4000,
            explain=False,
        )
        if envelope is None:
            return "Ask the Brain is disabled. Set `BRAIN_ASK_ENABLED=true` (and `BRAIN_ENABLED=true`) to opt in."
        answer = envelope.get("answer") or "_no answer_"
        citations = envelope.get("citations") or []
        chain_hash = envelope.get("chain_hash") or ""
        cite_lines = []
        for c in citations[:5]:
            head = c.get("headline") or c.get("atom_id")
            url = c.get("url")
            cite_lines.append(f"• <{url}|{head}>" if url else f"• {head}")
        cite_block = "\n*Citations*\n" + "\n".join(cite_lines) if cite_lines else ""
        chain_block = f"\n_chain: `{chain_hash[:12]}`_" if chain_hash else ""
        return f"{answer}{cite_block}{chain_block}"

    def verify_slack_signature(self, body: bytes, headers: dict, org_id: int | None = None) -> bool:
        """Verify request came from Slack using the signing secret.

        In on-prem mode the BYO ``signing_secret`` is loaded from the stored
        secret config when ``org_id`` is provided.
        """
        settings = get_settings()
        signing_secret = settings.SLACK_SIGNING_SECRET
        if not signing_secret:
            logger.warning(
                "SLACK_SIGNING_SECRET is not configured — rejecting webhook. "
                "Set the secret in environment variables to enable Slack events."
            )
            return False

        timestamp = headers.get("x-slack-request-timestamp", "")
        if not timestamp:
            logger.debug("Slack signature verification failed: missing timestamp header")
            return False
        time_diff = abs(time.time() - int(timestamp))
        if time_diff > 300:
            logger.debug(
                "Slack signature verification failed: timestamp too old (%.0fs)",
                time_diff,
            )
            return False

        sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"
        my_sig = (
            "v0="
            + hmac.new(
                signing_secret.encode(),
                sig_basestring.encode(),
                hashlib.sha256,
            ).hexdigest()
        )
        their_sig = headers.get("x-slack-signature", "")
        match = hmac.compare_digest(my_sig, their_sig)
        if not match:
            logger.debug(
                "Slack signature mismatch: computed=%s received=%s",
                my_sig[:16] + "…",
                their_sig[:16] + "…",
            )
        return match

    # ── Credential Lifecycle ─────────────────────────────────────────

    async def validate_credential(self, org_id: int, credential: str) -> bool:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(
                    f"{SLACK_API}/auth.test",
                    headers={"Authorization": f"Bearer {credential}"},
                )
                data = resp.json()
                return data.get("ok", False)
        except Exception:
            return False

    def get_stored_user_token(self, org_id: int) -> str | None:
        """Return the installer's user token (xoxp-) stored during OAuth.

        This token belongs to the workspace admin who installed the app and
        is used for operations that require a user context, such as inviting
        the bot to private channels via ``conversations.invite``.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if row and row.provider_data:
                return row.provider_data.get("installer_user_token") or None
        return None

    # ── AutoFix Block Kit View Builders ──────────────────────────────

    _TIER1_PAGE_SIZE = 5
    _TIER3_PAGE_SIZE = 5

    @staticmethod
    def _trunc(text: str, limit: int = 3000) -> str:
        """Truncate text to Slack limit with ellipsis."""
        if not text:
            return ""
        return text if len(text) <= limit else text[: limit - 1] + "\u2026"

    @staticmethod
    def _build_back_button(run_id: str, project_id: int) -> Dict[str, Any]:
        import json as _json

        return {
            "type": "button",
            "text": {"type": "plain_text", "text": "\u2190 Back to Summary", "emoji": True},
            "action_id": "autofix_back_to_summary",
            "value": _json.dumps({"run_id": run_id, "project_id": project_id}, separators=(",", ":")),
        }

    @staticmethod
    def _build_revert_button(item: Dict[str, Any]) -> Dict[str, Any]:
        import json as _json

        fid = item.get("finding_id", "")
        f_title = (item.get("title") or fid or "fix")[:30]
        action_value = _json.dumps(
            {
                "finding_id": fid,
                "merge_sha": item.get("merge_sha", ""),
                "pr_number": item.get("pr_number"),
                "branch": item.get("branch", ""),
                "run_id": item.get("run_id", ""),
                "project_id": item.get("project_id", ""),
            },
            separators=(",", ":"),
        )
        return {
            "type": "button",
            "text": {"type": "plain_text", "text": f"Revert: {f_title}", "emoji": False},
            "style": "danger",
            "action_id": "autofix_revert",
            "value": action_value,
            "confirm": {
                "title": {"type": "plain_text", "text": "Revert this fix?"},
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"Revert the auto-merged fix for *{f_title}*? This will open a revert PR and block re-merging."
                    ),
                },
                "confirm": {"type": "plain_text", "text": "Yes, revert"},
                "deny": {"type": "plain_text", "text": "Cancel"},
            },
        }

    @staticmethod
    def _build_summary_blocks(
        *,
        project_name: str,
        project_id: int,
        run_id: str,
        status: str,
        total_findings: int,
        prs_raised: int,
        prs_merged: int,
        pending_review: int,
        tier1_count: int,
        tier2_count: int,
        tier3_count: int,
        generated_at: str,
        revert_action: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        import json as _json

        display_name = project_name or f"Project #{project_id}"
        nav_value = _json.dumps({"run_id": run_id, "project_id": project_id}, separators=(",", ":"))
        status_text = "\u2705 Completed" if status in ("completed", "") else status

        tier1_label = f"Tier 1 \u2014 Merged ({tier1_count})"[:75]
        tier2_label = f"Tier 2 \u2014 Opened PRs ({tier2_count})"[:75]
        tier3_label = f"Tier 3 \u2014 Manual Fixes ({tier3_count})"[:75]

        blocks: list = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "\U0001f6e1\ufe0f AutoFix Security Summary",
                    "emoji": True,
                },
            },
            {"type": "divider"},
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Project*\n{display_name}"},
                    {"type": "mrkdwn", "text": f"*Project ID*\n`#{project_id}`"},
                    {"type": "mrkdwn", "text": f"*Run ID*\n`{run_id or 'N/A'}`"},
                    {"type": "mrkdwn", "text": f"*Status*\n{status_text}"},
                ],
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Total Findings*\n{total_findings}"},
                    {"type": "mrkdwn", "text": f"*PRs Raised*\n{prs_raised}"},
                    {"type": "mrkdwn", "text": f"*PRs Merged*\n{prs_merged}"},
                    {"type": "mrkdwn", "text": f"*Pending Review*\n{pending_review}"},
                ],
            },
            {"type": "divider"},
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f":red_circle: *Tier 1 \u2014 Auto-merged Fixes*\n"
                        f"{tier1_count} finding(s) were automatically patched and merged."
                        if tier1_count
                        else ":red_circle: *Tier 1 \u2014 Auto-merged Fixes*\nNo auto-merged fixes in this run."
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f":large_orange_circle: *Tier 2 \u2014 Opened PRs*\n"
                        f"{tier2_count} finding(s) have PRs opened for manual review."
                        if tier2_count
                        else ":large_orange_circle: *Tier 2 \u2014 Opened PRs*\nNo PRs opened for review."
                    ),
                },
            },
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f":large_yellow_circle: *Tier 3 \u2014 Manual Fixes Required*\n"
                        f"{tier3_count} finding(s) require manual developer intervention."
                        if tier3_count
                        else ":large_yellow_circle: *Tier 3 \u2014 Manual Fixes Required*\nNo manual fixes required."
                    ),
                },
            },
            {
                "type": "actions",
                "elements": [
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": tier1_label, "emoji": True},
                        "action_id": "autofix_view_tier1",
                        "value": nav_value,
                        **({"style": "primary"} if tier1_count > 0 else {}),
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": tier2_label, "emoji": True},
                        "action_id": "autofix_view_tier2",
                        "value": nav_value,
                    },
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": tier3_label, "emoji": True},
                        "action_id": "autofix_view_tier3",
                        "value": nav_value,
                    },
                ],
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": "Generated by CognitivTrust AutoFix"
                        + (f" \u00b7 {generated_at}" if generated_at else ""),
                    }
                ],
            },
        ]
        fallback = f"AutoFix Summary \u2014 {display_name}: {total_findings} findings"
        return {"text": fallback, "blocks": blocks}

    @classmethod
    def _build_tier1_blocks(
        cls,
        *,
        tier1_items: List[Dict[str, Any]],
        revert_items: List[Dict[str, Any]],
        revert_action: Dict[str, Any],
        run_id: str,
        project_id: int,
        page: int = 0,
    ) -> Dict[str, Any]:
        import json as _json

        from services.autofix_slack_display import (
            format_pr_link,
            is_tier1_merged_item,
            is_tier1_pending_ci_item,
            tier1_status_display,
        )

        page_size = cls._TIER1_PAGE_SIZE
        total = len(tier1_items)
        start = page * page_size
        end = start + page_size
        page_items = tier1_items[start:end]
        total_pages = max(1, (total + page_size - 1) // page_size)

        blocks: list = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": ":red_circle: Tier 1 \u2014 Merged Fixes",
                    "emoji": True,
                },
            },
            {"type": "divider"},
        ]

        if not page_items:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "_No Tier 1 merged fixes in this run._"},
                }
            )
        else:
            revert_map = {r.get("finding_id", ""): r for r in revert_items}
            for item in page_items:
                fid = item.get("finding_id", "")
                title = item.get("title") or fid
                file_path = item.get("file_path") or "Unknown file"
                diff_stats = item.get("diff_stats") or ""
                pr_number = item.get("pr_number")
                pr_url = item.get("pr_url") or ""
                merge_sha = item.get("merge_sha") or ""
                status = item.get("status") or "merged"
                revert_status = item.get("revert_status") or "available"

                sha_short = merge_sha[:7] if merge_sha else "N/A"

                simulation_verdict = item.get("simulation_verdict") or ""
                status_icon, status_display = tier1_status_display(item)
                pr_link = format_pr_link(pr_url, pr_number) or "PR not created"

                text_parts = [
                    f"*{cls._trunc(title, 200)}*",
                    f":file_folder: `{cls._trunc(file_path, 150)}`",
                    f":twisted_rightwards_arrows: {pr_link}",
                ]
                if is_tier1_merged_item(item) or merge_sha:
                    text_parts.append(f":git-commit: Merge SHA: `{sha_short}`")
                text_parts.append(f"{status_icon} Status: {status_display}")
                if diff_stats:
                    text_parts.insert(2, f":pencil: {diff_stats}")
                if simulation_verdict and simulation_verdict not in ("not_run", ""):
                    text_parts.append(f":robot_face: Simulation: `{simulation_verdict}`")

                blocks.append(
                    {
                        "type": "section",
                        "text": {"type": "mrkdwn", "text": cls._trunc("\n".join(text_parts))},
                    }
                )

                btn_elements: list = []
                is_merged = is_tier1_merged_item(item)
                is_pending_ci = is_tier1_pending_ci_item(item)
                if not is_pending_ci and is_merged and revert_status != "reverted" and fid in revert_map:
                    btn_elements.append(cls._build_revert_button(revert_map[fid]))
                elif revert_status == "reverted":
                    btn_elements.append(
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": ":arrows_counterclockwise: Reverted", "emoji": True},
                            "action_id": "autofix_revert_noop",
                            "value": "reverted",
                        }
                    )
                if btn_elements:
                    blocks.append({"type": "actions", "elements": btn_elements})
                blocks.append({"type": "divider"})

        # Footer: Back (left) · Previous · Revert All · Next (right)
        footer_elements: list = [cls._build_back_button(run_id, project_id)]
        if page > 0:
            prev_meta = {"run_id": run_id, "project_id": project_id, "page": page - 1}
            footer_elements.append(
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "\u2190 Previous", "emoji": True},
                    "action_id": "autofix_tier1_page",
                    "value": _json.dumps(prev_meta, separators=(",", ":")),
                }
            )
        if revert_action and len([i for i in tier1_items if i.get("revert_status") != "reverted"]) > 1:
            all_value = _json.dumps(revert_action, separators=(",", ":"))[:2000]
            footer_elements.append(
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Revert All", "emoji": False},
                    "style": "danger",
                    "action_id": "autofix_revert_all",
                    "value": all_value,
                    "confirm": {
                        "title": {"type": "plain_text", "text": "Revert all fixes?"},
                        "text": {
                            "type": "mrkdwn",
                            "text": "This will open revert PRs for *all* auto-merged findings in this run.",
                        },
                        "confirm": {"type": "plain_text", "text": "Yes, revert all"},
                        "deny": {"type": "plain_text", "text": "Cancel"},
                    },
                }
            )
        if end < total:
            next_meta = {"run_id": run_id, "project_id": project_id, "page": page + 1}
            footer_elements.append(
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Next \u2192", "emoji": True},
                    "action_id": "autofix_tier1_page",
                    "value": _json.dumps(next_meta, separators=(",", ":")),
                }
            )
        if footer_elements:
            blocks.append({"type": "actions", "elements": footer_elements[:10]})

        if total_pages > 1:
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": f"Page {page + 1} of {total_pages} \u00b7 {total} total finding(s)"}
                    ],
                }
            )

        fallback = f"Tier 1 Merged Fixes \u2014 {total} finding(s)"
        return {"text": fallback, "blocks": blocks[:50]}

    @classmethod
    def _build_tier2_blocks(
        cls,
        tier2_items: List[Dict[str, Any]],
        *,
        run_id: str,
        project_id: int,
        selected_idx: Optional[int] = None,
    ) -> Dict[str, Any]:
        import json as _json

        blocks: list = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": ":large_orange_circle: Tier 2 \u2014 Opened PRs",
                    "emoji": True,
                },
            },
            {"type": "divider"},
        ]

        if not tier2_items:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "_No Tier 2 PRs opened in this run._"},
                }
            )
            blocks.append({"type": "actions", "elements": [cls._build_back_button(run_id, project_id)]})
            return {"text": "Tier 2 \u2014 Opened PRs", "blocks": blocks[:50]}

        # Build dropdown options (max 100 per Slack limit, but we cap at 50 for safety)
        options = []
        for i, item in enumerate(tier2_items[:50]):
            title = item.get("title") or f"Finding {i + 1}"
            pr_num = item.get("pr_number")
            file_path = item.get("file_path") or ""
            label = f"#{pr_num} {title} \u2014 {file_path}" if pr_num else f"{title} \u2014 {file_path}"
            label = label[:75]
            opt_value = _json.dumps({"run_id": run_id, "project_id": project_id, "idx": i}, separators=(",", ":"))
            options.append(
                {
                    "text": {"type": "plain_text", "text": label, "emoji": False},
                    "value": opt_value,
                }
            )

        select_element: Dict[str, Any] = {
            "type": "static_select",
            "placeholder": {"type": "plain_text", "text": "Select a PR/finding to view details"},
            "action_id": "autofix_tier2_select_pr",
            "options": options,
        }
        if selected_idx is not None and 0 <= selected_idx < len(options):
            select_element["initial_option"] = options[selected_idx]

        blocks.append(
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": (
                        f"*{len(tier2_items)} PR(s) awaiting manual review and merge.*\n"
                        "Use the dropdown below to view details for each PR/finding."
                    ),
                },
            }
        )
        blocks.append({"type": "actions", "elements": [select_element]})

        # Show details for selected item
        if selected_idx is not None and 0 <= selected_idx < len(tier2_items):
            from services.autofix_slack_display import format_impact_display, format_pr_link, format_severity_display

            item = tier2_items[selected_idx]
            title = item.get("title") or "Unknown"
            file_path = item.get("file_path") or "Unknown file"
            severity = format_severity_display(str(item.get("severity") or ""))
            impact = format_impact_display(str(item.get("impact") or ""))
            pr_number = item.get("pr_number")
            pr_url = item.get("pr_url") or ""
            status = item.get("status") or "review required"
            review_guidance = (
                item.get("review_guidance") or "Manual review and merge are required before this fix is applied."
            )

            pr_link = format_pr_link(pr_url, pr_number)
            sev_emoji = _SEVERITY_EMOJI.get((severity or "").lower(), ":large_orange_circle:")

            ci_failed_note = ""
            if "CI failed" in status or "downgraded" in status:
                ci_failed_note = "\n:warning: *CI failed* — this PR was downgraded from Tier-1. Please investigate CI failures before merging."

            detail_lines = [
                f"*{cls._trunc(title, 200)}*",
                f":file_folder: `{cls._trunc(file_path, 150)}`",
                f"{sev_emoji} Severity: *{severity}*",
                f":warning: Impact: {cls._trunc(impact, 300)}",
            ]
            if pr_link:
                detail_lines.append(f":twisted_rightwards_arrows: {pr_link}")
            detail_lines.extend(
                [
                    f":hourglass: Status: *{status}*{ci_failed_note}",
                    "",
                    f":spiral_note_pad: _Review guidance:_ {cls._trunc(review_guidance, 400)}",
                ]
            )
            blocks.append({"type": "divider"})
            blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cls._trunc("\n".join(detail_lines))}})

            action_elements: list = [cls._build_back_button(run_id, project_id)]
            if pr_url:
                action_elements.append(
                    {
                        "type": "button",
                        "text": {"type": "plain_text", "text": "View PR", "emoji": True},
                        "url": pr_url,
                        "style": "primary",
                    }
                )
            blocks.append({"type": "actions", "elements": action_elements[:10]})
        else:
            blocks.append({"type": "actions", "elements": [cls._build_back_button(run_id, project_id)]})

        return {"text": "Tier 2 \u2014 Opened PRs", "blocks": blocks[:50]}

    @classmethod
    def _build_tier3_blocks(
        cls,
        tier3_items: List[Dict[str, Any]],
        *,
        run_id: str,
        project_id: int,
        page: int = 0,
    ) -> Dict[str, Any]:
        import json as _json

        page_size = cls._TIER3_PAGE_SIZE
        total = len(tier3_items)
        start = page * page_size
        end = start + page_size
        page_items = tier3_items[start:end]
        total_pages = max(1, (total + page_size - 1) // page_size)

        blocks: list = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": ":large_yellow_circle: Tier 3 \u2014 Manual Fixes",
                    "emoji": True,
                },
            },
            {"type": "divider"},
        ]

        if not page_items:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "_No Tier 3 manual fixes in this run._"},
                }
            )
        else:
            from services.autofix_slack_display import (
                copy_prompt_button_value,
                format_impact_display,
                format_severity_display,
            )

            for item in page_items:
                title = item.get("title") or "Unknown"
                file_path = item.get("file_path") or "Unknown file"
                severity = format_severity_display(str(item.get("severity") or ""))
                impact = format_impact_display(str(item.get("impact") or ""))
                reason = item.get("no_patch_reason") or "Fix requires manual developer review."
                prompt = item.get("developer_prompt") or ""
                technical_note = item.get("technical_note") or ""
                finding_id = item.get("finding_id") or ""

                sev_emoji = _SEVERITY_EMOJI.get((severity or "").lower(), ":large_yellow_circle:")
                detail_text = (
                    f"*{cls._trunc(title, 200)}*\n"
                    f":file_folder: `{cls._trunc(file_path, 150)}`\n"
                    f"{sev_emoji} Severity: *{severity}*\n"
                    f":warning: Impact: {cls._trunc(impact, 300)}\n"
                    f":information_source: {cls._trunc(reason, 200)}"
                )
                blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": cls._trunc(detail_text)}})
                if technical_note:
                    blocks.append(
                        {
                            "type": "context",
                            "elements": [
                                {
                                    "type": "mrkdwn",
                                    "text": f"_Technical note:_ `{cls._trunc(technical_note, 200)}`",
                                }
                            ],
                        }
                    )
                if prompt:
                    escaped = prompt.replace("&", "&amp;").replace(">", "&gt;").replace("<", "&lt;")
                    blocks.append(
                        {
                            "type": "section",
                            "text": {
                                "type": "mrkdwn",
                                "text": f":pencil: *Developer Prompt*\n```{cls._trunc(escaped, 2700)}```",
                            },
                            "accessory": {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "Copy", "emoji": False},
                                "action_id": "autofix_copy_prompt",
                                "value": copy_prompt_button_value(prompt, finding_id),
                            },
                        }
                    )
                blocks.append({"type": "divider"})

        footer_elements: list = [cls._build_back_button(run_id, project_id)]
        page_meta_base = {"run_id": run_id, "project_id": project_id}
        if page > 0:
            prev_meta = {**page_meta_base, "page": page - 1}
            footer_elements.append(
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "\u2190 Previous", "emoji": True},
                    "action_id": "autofix_tier3_page",
                    "value": _json.dumps(prev_meta, separators=(",", ":")),
                }
            )
        if end < total:
            next_meta = {**page_meta_base, "page": page + 1}
            footer_elements.append(
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Next \u2192", "emoji": True},
                    "action_id": "autofix_tier3_page",
                    "value": _json.dumps(next_meta, separators=(",", ":")),
                }
            )
        if footer_elements:
            blocks.append({"type": "actions", "elements": footer_elements[:10]})

        if total_pages > 1:
            blocks.append(
                {
                    "type": "context",
                    "elements": [
                        {"type": "mrkdwn", "text": f"Page {page + 1} of {total_pages} \u00b7 {total} total finding(s)"}
                    ],
                }
            )

        fallback = f"Tier 3 Manual Fixes \u2014 {total} finding(s)"
        return {"text": fallback, "blocks": blocks[:50]}

    @staticmethod
    def _fmt_autofix_summary_view(msg: "AutoFixRunMessage") -> Dict[str, Any]:
        """Render the new interactive summary view (Block Kit v2)."""
        run = msg
        tier1_items = getattr(run, "tier1_items", None) or []
        tier2_items = getattr(run, "tier2_items", None) or []
        tier3_items = getattr(run, "tier3_items", None) or []
        revert_action = getattr(run, "revert_action", None) or {}

        from services.autofix_slack_display import count_tier1_merged

        prs_merged = count_tier1_merged(tier1_items, tier1_count=run.tier_1)
        pending_review = len(tier2_items)

        return SlackPlugin._build_summary_blocks(
            project_name=getattr(run, "project_name", "") or f"Project #{run.project_id}",
            project_id=run.project_id,
            run_id=getattr(run, "run_id", "") or "",
            status=getattr(run, "status", "completed") or "completed",
            total_findings=run.total_findings,
            prs_raised=run.pull_requests_opened,
            prs_merged=prs_merged,
            pending_review=pending_review,
            tier1_count=run.tier_1,
            tier2_count=run.tier_2,
            tier3_count=run.tier_3,
            generated_at=getattr(run, "generated_at", "") or "",
            revert_action=revert_action,
        )

    # ── Interactive Block Actions ─────────────────────────────────────

    async def _dispatch_block_actions(self, org_id: Optional[int], payload: dict) -> dict:
        """Dispatch a Slack ``block_actions`` interactivity payload.

        Called from :meth:`handle_webhook` when ``payload["type"] == "block_actions"``.
        Returns with ``_skip_persist=True`` so the route layer does not try to
        persist the interaction as a webhook event.
        """
        actions = payload.get("actions") or []
        if not actions:
            return {"_skip_persist": True, "status": "no_actions"}

        # Slack sends the channel as a nested object in block_actions
        channel_obj = payload.get("channel") or {}
        channel = channel_obj.get("id") if isinstance(channel_obj, dict) else str(channel_obj or "")
        message = payload.get("message") or {}
        message_ts = message.get("ts") or payload.get("message_ts") or ""
        response_url = payload.get("response_url") or ""

        # Resolve org_id if not already known (dev mode fallback)
        if org_id is None:
            org_id_env = _dev_org_id()
            if not org_id_env:
                return {"_skip_persist": True, "status": "unknown_org"}
            org_id = org_id_env

        results = []
        for action in actions:
            action_id = action.get("action_id", "")
            # static_select uses selected_option.value; buttons use value
            if action.get("type") == "static_select":
                selected = action.get("selected_option") or {}
                action_value = selected.get("value", "")
            else:
                action_value = action.get("value", "")

            result = await self.handle_block_action(
                action_id=action_id,
                action_value=action_value,
                org_id=org_id,
                channel=channel,
                message_ts=message_ts,
                response_url=response_url,
            )
            results.append(result)

        return {"_skip_persist": True, "status": "handled", "results": results}

    async def handle_block_action(
        self,
        *,
        action_id: str,
        action_value: str,
        org_id: int,
        channel: str,
        message_ts: str,
        response_url: str | None = None,
    ) -> dict:
        """Dispatch an interactive block action.

        Handles tier navigation (view tier details / back to summary / paginate),
        Tier 2 PR selection, and Tier 1 revert actions.

        Navigation actions use ``chat.update`` to replace the current message.
        Revert actions post a thread reply and leave the message in place.
        """
        import json as _json

        # ── Tier navigation actions ───────────────────────────────────
        _NAV_ACTIONS = {
            "autofix_view_tier1",
            "autofix_view_tier2",
            "autofix_view_tier3",
            "autofix_back_to_summary",
            "autofix_tier1_page",
            "autofix_tier3_page",
            "autofix_tier2_select_pr",
        }
        if action_id in _NAV_ACTIONS:
            return await self._handle_nav_action(
                action_id=action_id,
                action_value=action_value,
                org_id=org_id,
                channel=channel,
                message_ts=message_ts,
            )

        # ── Revert actions ────────────────────────────────────────────
        if action_id in ("autofix_revert", "autofix_revert_all"):
            try:
                payload = _json.loads(action_value) if action_value else {}
            except Exception:
                return {"ok": False, "error": "malformed_action_value"}

            finding_id = payload.get("finding_id", "")
            run_id = payload.get("run_id", "")
            project_id = payload.get("project_id", "")

            if not finding_id and action_id == "autofix_revert":
                return {"ok": False, "error": "missing_finding_id"}

            if action_id == "autofix_revert_all":
                # Dispatch to Celery bulk revert task
                try:
                    from celery_app import celery

                    celery.send_task(
                        "tasks.autofix_tasks.revert_autofix_merges",
                        kwargs={
                            "project_id": int(project_id or 0),
                            "run_id": str(run_id or ""),
                            "merge_shas": payload.get("merge_shas") or [],
                            "branch": payload.get("branch", ""),
                        },
                        queue="analysis",
                    )
                    status = "revert_all_queued"
                    detail = f"Bulk revert queued for run {run_id}"
                except Exception as exc:
                    status = "revert_all_error"
                    detail = str(exc)[:200]
            else:
                try:
                    from project_analysis.Auto.watchdog.auto_revert import trigger_revert

                    revert_result = await trigger_revert(
                        org_id=org_id,
                        project_id=project_id,
                        run_id=run_id,
                        finding_id=finding_id,
                        merge_sha=payload.get("merge_sha", ""),
                        pr_number=payload.get("pr_number"),
                        branch=payload.get("branch", ""),
                        idempotency_key=f"slack_revert:{finding_id}:{payload.get('merge_sha', '')}",
                    )
                    status = "reverted" if revert_result.get("success") else "revert_failed"
                    detail = revert_result.get("pr_url") or revert_result.get("error", "")
                except ImportError:
                    status = "revert_unavailable"
                    detail = "auto_revert module not loaded"
                except Exception as exc:
                    status = "revert_error"
                    detail = str(exc)[:200]

            try:
                if status in ("reverted", "revert_all_queued"):
                    ack_text = (
                        f":arrows_counterclockwise: Revert initiated for `{finding_id or 'all merges'}`: {detail}"
                    )
                else:
                    ack_text = f":x: Revert failed for `{finding_id or 'all merges'}`: {detail}"
                await self.send_message(
                    org_id=org_id,
                    channel=channel,
                    text=ack_text,
                    thread_ts=message_ts,
                )
            except Exception:
                pass

            return {"ok": status in ("reverted", "revert_all_queued"), "status": status, "detail": detail}

        # No-op for already-reverted buttons
        if action_id == "autofix_revert_noop":
            return {"ok": True, "status": "noop"}

        if action_id == "autofix_copy_prompt":
            return await self._handle_copy_prompt(action_value=action_value, response_url=response_url)

        return {"ok": False, "error": f"unknown_action_id:{action_id}"}

    async def _handle_copy_prompt(
        self,
        *,
        action_value: str,
        response_url: str | None,
    ) -> dict:
        """Post an ephemeral message with the full developer prompt for easy copying."""
        import json as _json

        import httpx

        if not response_url:
            return {"ok": False, "error": "missing_response_url"}
        try:
            payload = _json.loads(action_value) if action_value else {}
        except Exception:
            return {"ok": False, "error": "malformed_action_value"}

        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            return {"ok": False, "error": "empty_prompt"}

        safe_prompt = prompt.replace("`", "'")
        body = {
            "response_type": "ephemeral",
            "replace_original": False,
            "text": "Developer Prompt — select and copy the text below:",
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": f"```{safe_prompt}```",
                    },
                }
            ],
        }
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(response_url, json=body)
                resp.raise_for_status()
        except Exception as exc:
            logger.warning("autofix_copy_prompt failed: %s", exc)
            return {"ok": False, "error": str(exc)[:200]}
        return {"ok": True, "status": "copy_prompt_sent"}

    async def _handle_nav_action(
        self,
        *,
        action_id: str,
        action_value: str,
        org_id: int,
        channel: str,
        message_ts: str,
    ) -> dict:
        """Load report from DB and replace the Slack message with the requested view."""
        import json as _json

        try:
            meta = _json.loads(action_value) if action_value else {}
        except Exception:
            return {"ok": False, "error": "malformed_action_value"}

        run_id = str(meta.get("run_id") or "")
        project_id = int(meta.get("project_id") or 0)
        page = int(meta.get("page") or 0)
        if action_id in ("autofix_view_tier1", "autofix_view_tier3"):
            page = 0
        selected_idx = meta.get("idx")
        if selected_idx is not None:
            selected_idx = int(selected_idx)

        # Load report from DB
        report: Optional[dict] = None
        project_name = f"Project #{project_id}"
        from database.db import get_db_session

        with get_db_session() as session:
            if run_id:
                from database.models.autofix_run_models import AutoFixRun

                run_row = session.query(AutoFixRun).filter(AutoFixRun.job_id == run_id).first()
                if run_row and run_row.result_json:
                    report = run_row.result_json
            if project_id:
                try:
                    from database.models.project_models import Project

                    proj = session.query(Project).filter(Project.id == project_id).first()
                    if proj and proj.name:
                        project_name = proj.name
                except Exception:
                    pass

        if not report:
            logger.warning(
                "handle_nav_action: run_id=%s not found in DB for action=%s",
                run_id,
                action_id,
            )
            return {"ok": False, "error": "run_not_found"}

        from services.autofix_chat_notify import (
            build_autofix_summary_from_report,
            collect_tier1_revert_items,
            collect_tier1_slack_items,
            collect_tier2_slack_items,
            collect_tier3_slack_items,
            load_unified_findings,
        )

        uf = load_unified_findings(project_id)

        if action_id == "autofix_back_to_summary":
            summary = build_autofix_summary_from_report(report)
            td = summary.get("tier_distribution") or {}
            tier1_items = collect_tier1_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
            tier2_items = collect_tier2_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
            tier3_items = collect_tier3_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
            from services.autofix_slack_display import count_tier1_merged

            prs_merged = count_tier1_merged(
                tier1_items,
                tier1_count=int(td.get("TIER_1") or 0),
            )
            blocks_payload = self._build_summary_blocks(
                project_name=project_name,
                project_id=project_id,
                run_id=run_id,
                status="completed",
                total_findings=int(summary.get("total_findings") or 0),
                prs_raised=int(summary.get("pull_requests_opened") or 0),
                prs_merged=prs_merged,
                pending_review=len(tier2_items),
                tier1_count=int(td.get("TIER_1") or 0),
                tier2_count=int(td.get("TIER_2") or 0),
                tier3_count=int(td.get("TIER_3") or 0),
                generated_at="",
            )

        elif action_id in ("autofix_view_tier1", "autofix_tier1_page"):
            from services.autofix_slack_display import clamp_page

            tier1_items = collect_tier1_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
            revert_items = collect_tier1_revert_items(report, run_id=run_id, project_id=project_id)
            page = clamp_page(page, len(tier1_items), self._TIER1_PAGE_SIZE)
            blocks_payload = self._build_tier1_blocks(
                tier1_items=tier1_items,
                revert_items=revert_items,
                revert_action={},
                run_id=run_id,
                project_id=project_id,
                page=page,
            )

        elif action_id in ("autofix_view_tier2", "autofix_tier2_select_pr"):
            tier2_items = collect_tier2_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
            blocks_payload = self._build_tier2_blocks(
                tier2_items,
                run_id=run_id,
                project_id=project_id,
                selected_idx=selected_idx,
            )

        elif action_id in ("autofix_view_tier3", "autofix_tier3_page"):
            from services.autofix_slack_display import clamp_page

            tier3_items = collect_tier3_slack_items(report, run_id=run_id, project_id=project_id, unified_findings=uf)
            page = clamp_page(page, len(tier3_items), self._TIER3_PAGE_SIZE)
            blocks_payload = self._build_tier3_blocks(
                tier3_items,
                run_id=run_id,
                project_id=project_id,
                page=page,
            )

        else:
            return {"ok": False, "error": f"unhandled_nav_action:{action_id}"}

        try:
            await self.update_message(
                org_id=org_id,
                channel=channel,
                ts=message_ts,
                blocks=blocks_payload["blocks"],
                text=blocks_payload.get("text", "AutoFix"),
            )
        except Exception as exc:
            logger.warning("chat.update failed for action=%s: %s", action_id, exc)
            return {"ok": False, "error": f"update_failed:{exc}"}

        return {"ok": True, "action": action_id}

    # ── Channel Resolution & Auto-join ───────────────────────────────

    async def resolve_and_join_channel(self, org_id: int, channel_name_or_id: str) -> dict:
        """Resolve a channel name or ID, join it if needed, and return its ID.

        Accepts any of the following formats:
            - Channel ID:   ``C0123456789``  /  ``G0123456789``
            - Name:         ``security-alerts``
            - Name w/ #:    ``#security-alerts``

        Public channels are joined automatically via ``conversations.join``.
        ``chat:write.public`` covers posting even if join fails.

        Private channels: the bot can only see channels it is already a member
        of via its bot token.  The user must run ``/invite @CognitivTrust``
        inside the private channel first; after that the bot can find and use
        the channel.
        """
        token = self.get_stored_token(org_id) or _get_dev_token()
        if not token:
            return {"ok": False, "error": "No bot token available"}

        raw = channel_name_or_id.strip().lstrip("#")
        if not raw:
            return {"ok": False, "error": "Channel name or ID is required"}

        headers = {"Authorization": f"Bearer {token}"}

        # ── Slack channel ID heuristic ────────────────────────────────
        # Slack IDs are UPPERCASE alphanumeric only (no dashes, no lowercase).
        # Channel names are always lowercase and often contain dashes.
        # Prefixes:  C = public channel,  G = private group,  D = DM.
        _raw_upper = raw.upper()
        _looks_like_id = (
            len(raw) >= 8
            and raw == _raw_upper  # must already be uppercase
            and raw.isalnum()  # no dashes or other separators
            and raw[0] in ("C", "G", "D")
        )
        # G-prefixed IDs belong to private channels / groups.
        _id_is_private = _looks_like_id and raw[0] == "G"

        async with httpx.AsyncClient(timeout=15) as client:
            # ── Step 1: resolve name → ID ─────────────────────────────
            channel_id: str | None = None
            is_private = _id_is_private
            already_member = False

            if _looks_like_id:
                # Trust it as-is; membership is verified during join below.
                channel_id = raw
            else:
                # Walk paginated conversations.list (bot token).
                # Private channels only appear here if the bot is already
                # a member — that is intentional.
                target = raw.lower()
                cursor = None
                for _ in range(20):
                    params: dict = {
                        "types": "public_channel,private_channel",
                        "limit": 200,
                        "exclude_archived": "true",
                    }
                    if cursor:
                        params["cursor"] = cursor
                    resp = await client.get(
                        f"{SLACK_API}/conversations.list",
                        headers=headers,
                        params=params,
                    )
                    data = resp.json()
                    if not data.get("ok"):
                        return {
                            "ok": False,
                            "error": (f"Could not list channels: {data.get('error')}"),
                        }
                    for ch in data.get("channels", []):
                        if ch.get("name", "").lower() == target:
                            channel_id = ch["id"]
                            is_private = ch.get("is_private", False)
                            already_member = ch.get("is_member", False)
                            break
                    if channel_id:
                        break
                    cursor = (data.get("response_metadata") or {}).get("next_cursor")
                    if not cursor:
                        break

            if not channel_id:
                return {
                    "ok": False,
                    "error": (
                        f"Channel '{raw}' not found. "
                        "For private channels, first type "
                        "`/invite @CognitivTrust` inside the channel in "
                        "Slack, then try again."
                    ),
                }

            # ── Step 2: join the channel ──────────────────────────────
            if already_member:
                logger.info(
                    "Bot already member of channel %s (org=%s private=%s)",
                    channel_id,
                    org_id,
                    is_private,
                )
                return {
                    "ok": True,
                    "channel_id": channel_id,
                    "already_member": True,
                }

            join_resp = await client.post(
                f"{SLACK_API}/conversations.join",
                headers=headers,
                json={"channel": channel_id},
            )
            join_data = join_resp.json()
            join_ok = join_data.get("ok", False)
            join_err = join_data.get("error", "")

            if join_ok or join_err in ("already_in_channel",):
                logger.info(
                    "Bot joined channel %s (org=%s private=%s)",
                    channel_id,
                    org_id,
                    is_private,
                )
                return {
                    "ok": True,
                    "channel_id": channel_id,
                    "already_member": False,
                }

            # ``method_not_applicable`` means Slack rejected join because it
            # is a private channel.  Tell the user to invite the bot first.
            if join_err in ("method_not_applicable", "cant_invite_self"):
                return {
                    "ok": False,
                    "error": (
                        f"Cannot join private channel '{raw}' automatically. "
                        "Run `/invite @CognitivTrust` inside the channel in "
                        "Slack, then try again."
                    ),
                }

            # For public channels a join failure is non-fatal:
            # chat:write.public lets the bot post without being a member.
            if not is_private:
                logger.warning(
                    "conversations.join failed for public channel %s (org=%s err=%s) — relying on chat:write.public",
                    channel_id,
                    org_id,
                    join_err,
                )
                return {
                    "ok": True,
                    "channel_id": channel_id,
                    "already_member": False,
                    "join_warning": join_err,
                }

            # Private channel + unexpected join error.
            logger.warning(
                "conversations.join failed for private channel %s (org=%s err=%s)",
                channel_id,
                org_id,
                join_err,
            )
            return {
                "ok": False,
                "error": (
                    f"Could not join private channel '{raw}' ({join_err}). "
                    "Run `/invite @CognitivTrust` inside the channel in "
                    "Slack, then try again."
                ),
            }

    # ── Config Update ────────────────────────────────────────────────

    def update_config(self, org_id: int, config_updates: dict) -> dict:
        """Update plugin config fields (e.g. notification_channel) without re-connecting."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if not row or row.status != "connected":
                return {"ok": False, "error": "Plugin not connected"}
            # Build a NEW dict so SQLAlchemy detects the JSON column as modified.
            # Mutating the existing dict in-place and re-assigning the same
            # object reference can silently skip the UPDATE.
            merged = {**(row.config or {}), **config_updates}
            row.config = merged
            session.flush()
            return {"ok": True, "config": merged}

    def get_full_config(self, org_id: int) -> Optional[dict]:
        """Return the stored config for this plugin + org.

        If ``SLACK_DEV_CHANNEL`` is set, it is overlaid as the effective
        ``notification_channel`` so the UI reflects the channel actually used.
        """
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            cfg = dict(row.config or {}) if row else {}

        # Surface the dev-mode channel override in the UI config so the
        # notification channel picker reflects what the bot actually uses.
        dev_ch = _dev_channel()
        if dev_ch and not cfg.get("notification_channel"):
            cfg["notification_channel"] = dev_ch

        return cfg or None


plugin = SlackPlugin()
