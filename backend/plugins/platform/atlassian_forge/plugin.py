"""Atlassian Forge unified plugin — Jira + Confluence Cloud bot identity.

Authentication Modes
~~~~~~~~~~~~~~~~~~~~
This plugin supports three connection modes selected via the deployment picker:

1. **cloud_forge** (Recommended)
   Atlassian Forge app with ``appSystemToken`` — the app acts as a named bot
   user independent of any human account.  Tokens are passed per-invocation
   via the ``x-forge-oauth-system`` header and cached in-memory.

2. **cloud_oauth**
   Standard OAuth 2.0 3LO with a service account.  Refresh tokens are stored
   in ``plugin_configs``.

3. **data_center**
   Personal Access Token on a Jira/Confluence Data Center instance.  PAT is
   stored encrypted in ``plugin_configs.access_token``.

Internal Plugin Sync
~~~~~~~~~~~~~~~~~~~~
When a connection is established, this plugin upserts ``plugin_configs`` rows
for both ``atlassian_forge_jira`` and ``atlassian_forge_confluence`` so that
the platform can discover connected ticket/KB plugins by category lookup.
Internal plugins share the same ``forge_installation_id`` and credentials.

Webhook Routing
~~~~~~~~~~~~~~~
All Forge events arrive at ``POST /v1/plugins/atlassian_forge/webhooks``.
- Forge events carry a Forge Invocation Token (FIT) in ``Authorization``.
- ``verify_webhook_signature`` uses :class:`ForgeInvocationVerifier` for Forge
  and HMAC for OAuth/PAT modes.
- ``resolve_org_id`` maps ``forge_installation_id`` → ``org_id`` for Forge.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
from datetime import UTC, datetime
from typing import Any, Optional, Set

import httpx

from core.config import get_settings
from database.db import get_db_session
from database.repositories.plugin_repo import PluginConfigRepository
from plugins.base import BasePlugin, CredentialPolicy, CredentialResult
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.platform.atlassian_forge import get_forge_token_manager
from plugins.platform.atlassian_forge.event_normalizer import ForgeEventNormalizer
from plugins.platform.atlassian_forge.fit_verifier import (
    FITVerificationError,
    ForgeInvocationVerifier,
)

logger = logging.getLogger(__name__)

_ATLASSIAN_TOKEN_URL = "https://auth.atlassian.com/oauth/token"
_ATLASSIAN_ACCESSIBLE_RESOURCES = "https://api.atlassian.com/oauth/token/accessible-resources"
_CLOUD_SCOPES = (
    "read:jira-work write:jira-work read:jira-user manage:jira-webhook "
    "read:confluence-content.all write:confluence-content "
    "read:confluence-user read:confluence-space.summary offline_access"
)

# Internal plugin IDs that this shared plugin manages
_INTERNAL_JIRA_PLUGIN_ID = "atlassian_forge_jira"
_INTERNAL_CONFLUENCE_PLUGIN_ID = "atlassian_forge_confluence"


def _enqueue_internal_brain_backfills(org_id: int, products: list[str]) -> None:
    """Best-effort historical Brain sync for Forge-managed child plugins."""
    try:
        from services.brain_bridge import flags

        if not flags.enabled:
            return
        if "jira" in products and flags.ticket_backfill:
            from tasks.ticket_backfill_tasks import backfill_org_tickets

            backfill_org_tickets.delay(org_id, _INTERNAL_JIRA_PLUGIN_ID)
        if "confluence" in products and flags.docs_backfill:
            from tasks.docs_backfill_tasks import backfill_org_docs

            backfill_org_docs.delay(org_id, _INTERNAL_CONFLUENCE_PLUGIN_ID)
    except Exception:
        logger.debug("atlassian_forge.brain_backfill_enqueue_failed", extra={"org_id": org_id}, exc_info=True)


_JIRA_TICKET_EVENT_TO_KIND = {
    "issue.created": "ticket_created",
    "issue.updated": "ticket_updated",
    "issue.assigned": "ticket_updated",
    "issue.mentioned": "ticket_updated",
    "issue.comment.created": "ticket_updated",
    "issue.comment.updated": "ticket_updated",
    "issue.comment.deleted": "ticket_updated",
    "issue.comment.mentioned": "ticket_updated",
    "issue.attachment.created": "ticket_updated",
    "issue.attachment.deleted": "ticket_updated",
    "issue.deleted": "ticket_closed",
}

_JIRA_SPRINT_EVENT_TO_KIND = {
    "sprint.created": "sprint_started",
    "sprint.updated": "sprint_started",
    "sprint.completed": "sprint_closed",
}

_CONFLUENCE_EVENT_TO_KIND = {
    "page.created": "document_created",
    "page.updated": "document_updated",
    "page.deleted": "document_deleted",
    "page.archived": "document_deleted",
    "page.trashed": "document_deleted",
    "page.restored": "document_updated",
    "blog.created": "document_created",
    "blog.updated": "document_updated",
    "blog.deleted": "document_deleted",
}


def _event_time(payload: dict[str, Any]) -> str:
    return payload.get("timestamp") or payload.get("updated") or payload.get("created") or datetime.now(UTC).isoformat()


def _safe_actor(actor: Optional[str]) -> str:
    return str(actor or "unknown")


def _jira_status(raw: dict[str, Any]) -> Optional[str]:
    issue = raw.get("issue") if isinstance(raw.get("issue"), dict) else {}
    fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    status = fields.get("status") if isinstance(fields.get("status"), dict) else {}
    return status.get("name")


def _jira_assignee(raw: dict[str, Any]) -> Optional[str]:
    issue = raw.get("issue") if isinstance(raw.get("issue"), dict) else {}
    fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    assignee = fields.get("assignee") if isinstance(fields.get("assignee"), dict) else {}
    return assignee.get("displayName") or assignee.get("accountId")


def _jira_labels(raw: dict[str, Any]) -> list[str]:
    issue = raw.get("issue") if isinstance(raw.get("issue"), dict) else {}
    fields = issue.get("fields") if isinstance(issue.get("fields"), dict) else {}
    return [str(label) for label in fields.get("labels") or [] if label]


def _emit_forge_jira_to_brain(org_id: int, normalized: Any) -> None:
    kind = _JIRA_TICKET_EVENT_TO_KIND.get(normalized.event_type)
    is_sprint = normalized.event_type in _JIRA_SPRINT_EVENT_TO_KIND
    if not kind and is_sprint:
        kind = _JIRA_SPRINT_EVENT_TO_KIND[normalized.event_type]
    if not kind or not normalized.entity_id:
        return
    try:
        from services.brain_bridge import fork_emit_raw_ticket
    except Exception:
        logger.debug("atlassian_forge.brain_ticket_emit_unavailable", exc_info=True)
        return

    raw = normalized.payload or {}
    fork_emit_raw_ticket(
        {
            "org_id": org_id,
            "kind": kind,
            "event_time": _event_time(raw),
            "actor": _safe_actor(normalized.actor),
            "repo": "",
            "source": "jira",
            "external_id": str(normalized.entity_id),
            "payload": {
                "title": str(normalized.title or normalized.entity_id),
                "summary": None,
                "status": _jira_status(raw),
                "priority": None,
                "assignee": _jira_assignee(raw),
                "labels": _jira_labels(raw),
                "components": [],
                "sprint_id": str(normalized.entity_id) if is_sprint else None,
                "url": normalized.entity_url,
            },
            "raw": raw,
        }
    )


def _emit_forge_confluence_to_brain(org_id: int, normalized: Any) -> None:
    kind = _CONFLUENCE_EVENT_TO_KIND.get(normalized.event_type)
    if not kind or not normalized.entity_id:
        return
    try:
        from services.brain_bridge import fork_emit_raw_docs
    except Exception:
        logger.debug("atlassian_forge.brain_docs_emit_unavailable", exc_info=True)
        return

    raw = normalized.payload or {}
    fork_emit_raw_docs(
        {
            "org_id": org_id,
            "kind": kind,
            "event_time": _event_time(raw),
            "actor": _safe_actor(normalized.actor),
            "repo": "",
            "source": "confluence",
            "external_id": str(normalized.entity_id),
            "payload": {
                "title": str(normalized.title or normalized.entity_id),
                "summary": None,
                "authors": [_safe_actor(normalized.actor)] if normalized.actor else [],
                "tags": ["confluence"],
                "body_excerpt": None,
                "url": normalized.entity_url,
            },
            "raw": raw,
        }
    )


def _brain_category_for_forge_event(normalized: Any) -> str:
    if normalized.source_plugin_id == _INTERNAL_JIRA_PLUGIN_ID:
        if normalized.event_type in _JIRA_SPRINT_EVENT_TO_KIND:
            return "sprint"
        if normalized.event_type in _JIRA_TICKET_EVENT_TO_KIND:
            return "ticket"
    if normalized.source_plugin_id == _INTERNAL_CONFLUENCE_PLUGIN_ID:
        if normalized.event_type in _CONFLUENCE_EVENT_TO_KIND:
            return "page"
    return "unknown"


class AtlassianForgePlugin(BasePlugin):
    """Unified Atlassian plugin — Jira + Confluence via Forge, OAuth, or PAT.

    This plugin is the single user-visible entry point for all Atlassian
    integrations.  It manages the connection lifecycle for three modes and
    delegates product-specific actions (create ticket, fetch page, …) to the
    internal ``atlassian_forge_jira`` and ``atlassian_forge_confluence`` plugins.
    """

    plugin_id = "atlassian_forge"
    display_name = "Atlassian (Jira + Confluence)"
    category = PluginCategory.PLATFORM
    capabilities: Set[PluginCapability] = {
        PluginCapability.APP_INSTALL,
        PluginCapability.WEBHOOKS,
        PluginCapability.OAUTH,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.FORGE_SYSTEM_TOKEN,
        supports_refresh=False,
    )

    def __init__(self) -> None:
        self._verifier = ForgeInvocationVerifier()
        self._normalizer = ForgeEventNormalizer()
        self._token_manager = get_forge_token_manager()

    # ── Public URL helpers ────────────────────────────────────────────

    def get_app_install_url(self, site_url: str = "") -> str:
        """Return the Atlassian install URL for this Forge app.

        When *site_url* is provided (e.g. ``yourcompany`` or ``yourcompany.atlassian.net``)
        a per-site admin install URL is built.  Otherwise the Developer Console
        distribution URL from ``FORGE_INSTALL_URL`` is used — Atlassian prompts the
        admin to select their site.
        """
        settings = get_settings()
        forge_app_id = settings.FORGE_APP_ID
        if not forge_app_id:
            raise ValueError(
                "FORGE_APP_ID is not configured. Set it in your environment (ari:cloud:ecosystem::app/<uuid>)."
            )
        app_uuid = forge_app_id.split("/")[-1]

        if site_url:
            # Accept bare prefix ("mr-ct-app"), full host, or full URL.
            host = site_url.strip().removeprefix("https://").removeprefix("http://").rstrip("/")
            if "." not in host:
                host = f"{host}.atlassian.net"
            return f"https://{host}/admin/marketplace/install/{app_uuid}"

        # No site_url: use Developer Console distribution URL from env.
        if settings.FORGE_INSTALL_URL:
            return settings.FORGE_INSTALL_URL

        # Last-resort fallback built from the app UUID.
        return f"https://developer.atlassian.com/console/install/{app_uuid}"

    # ── APP_INSTALL lifecycle ─────────────────────────────────────────

    # ── Webhook handling ──────────────────────────────────────────────

    def verify_webhook_signature(self, body: bytes, headers: dict) -> tuple[bool, str]:
        """Verify inbound webhook. FIT (JWKS) for Forge; HMAC for OAuth/PAT.

        Forge Remote FIT tokens are signed by Atlassian's infrastructure using
        asymmetric RS256 — they are verified against Atlassian's public JWKS.
        There is no developer-configurable signing secret.
        """
        logger.debug(
            "forge_webhook_headers keys=%s auth_prefix=%s",
            list(headers.keys()),
            (headers.get("authorization", "") or "")[:40],
        )
        auth_header = headers.get("authorization", "")

        if auth_header.startswith("Bearer "):
            token = auth_header.split(" ", 1)[1]
            try:
                claims = self._verifier.verify(token)
                # Cache the appSystemToken from this invocation so it can be
                # used to call Atlassian APIs on behalf of the app.
                system_token = headers.get("x-forge-oauth-system", "")
                if system_token and claims.installation_id:
                    self._token_manager.store_token(claims.installation_id, system_token)
                    # Persist to DB so the token survives process restarts.
                    # access_token is encrypted at rest; the token lasts ~1h and
                    # is refreshed by the hourly heartbeat or any other Forge event.
                    self._persist_system_token(claims.installation_id, system_token)
                return True, "ok"
            except FITVerificationError as exc:
                logger.warning("forge_fit_invalid reason=%s", exc)
                return False, "fit_invalid"

        # OAuth/PAT mode — HMAC webhook signature
        signature = headers.get("x-hub-signature-256", "")
        if not signature:
            secret = get_settings().JIRA_WEBHOOK_SECRET
            if not secret:
                return True, "ok"
            return False, "signature_missing"

        secret = get_settings().JIRA_WEBHOOK_SECRET
        if not secret:
            return True, "ok"

        expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False, "hmac_mismatch"
        return True, "ok"

    def resolve_org_id(self, payload: dict, headers: dict) -> Optional[int]:
        """Resolve org_id from Forge installation ID or payload context."""
        auth_header = headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            return None

        import jwt as _jwt

        try:
            # Peek at claims without re-verifying (verification already done)
            unverified = _jwt.decode(
                auth_header.split(" ", 1)[1],
                options={"verify_signature": False, "verify_exp": False, "verify_aud": False},
                algorithms=["RS256", "ES256", "HS256"],
            )
            # FIT v2 stores installationId under app.installationId
            app_info = unverified.get("app", {})
            installation_id = (
                app_info.get("installationId") or unverified.get("ari") or unverified.get("installationId") or ""
            )
        except Exception:
            return None

        if not installation_id:
            return None

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = self._lookup_by_installation_id(repo, installation_id)
            if row:
                return row.org_id
        return None

    async def handle_webhook(
        self,
        org_id: Optional[int],
        payload: dict,
        headers: dict,
    ) -> dict:
        """Route Forge webhooks: lifecycle, heartbeat, or product events."""
        forge_event_type = self._normalizer.resolve_event_type(headers, payload)

        if self._normalizer.is_lifecycle_event(forge_event_type):
            return await self._handle_lifecycle(payload, headers, resolved_event_type=forge_event_type)

        if self._normalizer.is_heartbeat(forge_event_type):
            return await self._handle_heartbeat(payload, headers)

        if org_id is None:
            logger.warning(
                "atlassian_forge: product event with no org_id event_type=%s — skipping",
                forge_event_type,
            )
            return {"status": "no_org_id", "_skip_persist": True}

        # If this event carries a human-readable Jira site URL (*.atlassian.net),
        # opportunistically update the stored api_base_url so the UI can show the
        # site name instead of the opaque Confluence API URL.
        event_api_url = self._peek_fit_api_base_url(headers)
        if event_api_url and ".atlassian.net" in event_api_url:
            self._maybe_upgrade_api_base_url(org_id, event_api_url)

        # Normalize and dispatch to internal plugin
        normalized = self._normalizer.normalize(forge_event_type, payload)
        if normalized is None:
            return {"status": "ignored"}

        if normalized.source_plugin_id == _INTERNAL_JIRA_PLUGIN_ID:
            _emit_forge_jira_to_brain(org_id, normalized)
        elif normalized.source_plugin_id == _INTERNAL_CONFLUENCE_PLUGIN_ID:
            _emit_forge_confluence_to_brain(org_id, normalized)

        # Delegate to internal plugin's event handler
        target_plugin_id = normalized.source_plugin_id
        from plugins.registry import PluginRegistry

        internal = PluginRegistry.get(target_plugin_id)
        if internal and hasattr(internal, "process_normalized_event"):
            await internal.process_normalized_event(org_id, normalized)

        return {
            "status": "processed",
            "category": _brain_category_for_forge_event(normalized),
            "event_type": normalized.event_type,
            "source": target_plugin_id,
            "external_id": str(normalized.entity_id or ""),
            "metadata": {
                "entity_id": normalized.entity_id,
                "entity_url": normalized.entity_url,
                "title": normalized.title,
                "actor": normalized.actor,
                "source_plugin_id": normalized.source_plugin_id,
            },
        }

    # ── FIT peek helpers ──────────────────────────────────────────────────────

    @staticmethod
    def _decode_fit_payload(headers: dict) -> dict:
        """Return the unverified FIT JWT payload, or an empty dict on any error."""
        import base64 as _b64
        import json as _json

        auth = (headers.get("authorization") or "").strip()
        if not auth.startswith("Bearer "):
            return {}
        try:
            parts = auth[7:].split(".")
            if len(parts) != 3:
                return {}
            pad = parts[1] + "=" * (4 - len(parts[1]) % 4)
            return _json.loads(_b64.urlsafe_b64decode(pad))
        except Exception:
            return {}

    def _peek_fit_installation_id(self, headers: dict) -> str:
        """Return the full installation ARI from the FIT token, or empty string."""
        fit = self._decode_fit_payload(headers)
        return fit.get("app", {}).get("installationId", "")

    def _peek_fit_api_base_url(self, headers: dict) -> str:
        """Return apiBaseUrl from the FIT token, or empty string."""
        fit = self._decode_fit_payload(headers)
        return fit.get("app", {}).get("apiBaseUrl", "")

    async def _handle_lifecycle(
        self,
        payload: dict,
        headers: dict,
        resolved_event_type: str = "",
    ) -> dict:
        """Handle Forge app lifecycle events (installed, uninstalled, upgraded).

        Forge lifecycle payloads have ``context`` as a string ARI
        (e.g. ``ari:cloud:confluence::site/...``), not a dict.
        ``apiBaseUrl`` is only available in the FIT token, so we peek at the
        Authorization header for it rather than relying on the payload.

        ``resolved_event_type`` is the event type already resolved by the
        normalizer from headers (most reliable source).  It is used as the
        primary signal for install/uninstall/upgrade detection; payload fields
        are only used as a fallback for older event formats.
        """
        # ``context`` may be a string ARI — only use it as a dict when it is one.
        ctx = payload.get("context")
        ctx_dict: dict = ctx if isinstance(ctx, dict) else {}

        # The full installation ARI comes from the FIT token; the payload only
        # carries the bare UUID in ``id``.
        fit_install_id = self._peek_fit_installation_id(headers)
        installation_id = (
            fit_install_id or payload.get("installationId") or payload.get("id") or ctx_dict.get("installationId") or ""
        )

        # Use the already-resolved event type (from headers/normalizer) as the
        # authoritative source; fall back to payload fields for legacy formats.
        event_sub_type = resolved_event_type or payload.get("eventType") or payload.get("type", "")
        api_base_url = (
            self._peek_fit_api_base_url(headers) or ctx_dict.get("apiBaseUrl") or payload.get("apiBaseUrl") or ""
        )

        logger.info(
            "atlassian_forge lifecycle event_type=%s installation_id=%s",
            event_sub_type,
            installation_id,
        )

        if "uninstalled" in event_sub_type:
            # Find and disconnect the org that owned this installation.
            unlinked_org_id: Optional[int] = None
            with get_db_session() as session:
                repo = PluginConfigRepository(session)
                row = self._lookup_by_installation_id(repo, installation_id)
                if row:
                    unlinked_org_id = row.org_id

            if unlinked_org_id is not None:
                await self.disconnect(unlinked_org_id)
                logger.info(
                    "atlassian_forge uninstalled org_id=%s installation_id=%s",
                    unlinked_org_id,
                    installation_id,
                )
            else:
                logger.warning(
                    "atlassian_forge uninstalled but no connected org found installation_id=%s",
                    installation_id,
                )

            return {"status": "uninstalled", "_skip_persist": True}

        if not installation_id:
            return {"status": "ignored", "_skip_persist": True}

        # Determine installed products from payload (may be a list or comma string)
        raw_products = payload.get("products") or payload.get("product") or []
        if isinstance(raw_products, str):
            raw_products = [p.strip().lower() for p in raw_products.split(",") if p.strip()]
        elif isinstance(raw_products, list):
            raw_products = [str(p).lower() for p in raw_products]
        installed_products = raw_products  # e.g. ["jira", "confluence"]

        # Auto-link strategy 1: match installer's Atlassian account to a platform user.
        # Only Atlassian admins can install a Forge app so the installer's account
        # is a reliable signal for which org owns this installation.
        installer_account_id = payload.get("installerAccountId", "")
        auto_org_id = self._lookup_installer_org(installer_account_id) if installer_account_id else None

        # Auto-link strategy 2: intent marker — org that recently clicked "Connect".
        # Stored by _connect_cloud_forge when it returns requires_install. Valid for
        # 30 minutes; consumed once used to avoid stale matches.
        if not auto_org_id:
            auto_org_id = self._consume_connecting_org_intent()
            if auto_org_id:
                logger.info(
                    "atlassian_forge auto_linking via connect-intent marker org_id=%s installation_id=%s",
                    auto_org_id,
                    installation_id,
                )

        # Auto-link strategy 3: single-org fallback.
        # When the installer hasn't linked their Atlassian OAuth to the platform
        # (no auth_accounts match) we can still auto-link safely when there is
        # exactly one org on the platform with no existing Forge connection.
        if not auto_org_id:
            auto_org_id = self._lookup_unlinked_org()
            if auto_org_id:
                logger.info(
                    "atlassian_forge auto_linking via single-org fallback org_id=%s installation_id=%s",
                    auto_org_id,
                    installation_id,
                )

        if auto_org_id:
            logger.info(
                "atlassian_forge auto_linking org_id=%s installation_id=%s installer=%s products=%s",
                auto_org_id,
                installation_id,
                installer_account_id,
                installed_products,
            )
            # Resolve human-readable site name (unauthenticated serverInfo + system token fallback)
            system_token = headers.get("x-forge-oauth-system", "")
            site_name = await self._fetch_site_name(api_base_url, system_token)
            await self._connect_cloud_forge(
                auto_org_id,
                {
                    "installation_id": installation_id,
                    "api_base_url": api_base_url,
                    "products": installed_products,
                    "site_name": site_name,
                    "access_token": system_token,
                },
            )
            # Validate credentials immediately after connecting
            try:
                health = await self.health_check(auto_org_id)
                self.update_credential_status(
                    auto_org_id,
                    "valid" if health.get("healthy") else "warning",
                    error=health.get("error") if not health.get("healthy") else None,
                )
                logger.info(
                    "atlassian_forge lifecycle health_check org_id=%s healthy=%s",
                    auto_org_id,
                    health.get("healthy"),
                )
            except Exception as exc:
                logger.warning(
                    "atlassian_forge lifecycle health_check failed org_id=%s: %s",
                    auto_org_id,
                    exc,
                )
            return {"status": "connected", "_skip_persist": True}

        # Cannot determine the org — log and drop the event.
        # This should not happen when the connect flow sets the intent marker.
        logger.warning(
            "atlassian_forge lifecycle unresolvable_org installation_id=%s installer=%s — "
            "no intent marker, no account match, no single-org fallback",
            installation_id,
            installer_account_id,
        )
        return {"status": "unresolvable", "_skip_persist": True}

    async def _handle_heartbeat(self, payload: dict, headers: dict) -> dict:
        """Handle hourly heartbeat — refresh token cache."""
        system_token = headers.get("x-forge-oauth-system", "")
        auth_header = headers.get("authorization", "")

        if system_token and auth_header.startswith("Bearer "):
            import jwt as _jwt

            try:
                unverified = _jwt.decode(
                    auth_header.split(" ", 1)[1],
                    options={"verify_signature": False},
                    algorithms=["HS256"],
                )
                installation_id = unverified.get("ari") or unverified.get("installationId", "")
                if installation_id:
                    self._token_manager.store_token(installation_id, system_token)
                    self._persist_system_token(installation_id, system_token)
                    logger.debug(
                        "atlassian_forge heartbeat token_refreshed installation_id=%s",
                        installation_id,
                    )
            except Exception as exc:
                logger.debug("atlassian_forge heartbeat token_parse_failed: %s", exc)

        purged = self._token_manager.purge_expired()
        if purged:
            logger.debug("atlassian_forge heartbeat purged=%d expired tokens", purged)

        return {"status": "heartbeat_ok", "_skip_persist": True}

    def get_connection_status(self, org_id: int) -> dict:
        """Extend base status with per-product (Jira / Confluence) visibility."""
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            row = repo.get_for_org(org_id, self.plugin_id)
            if not row:
                return {"connected": False, "status": "not_configured"}

            jira_row = repo.get_for_org(org_id, _INTERNAL_JIRA_PLUGIN_ID)
            conf_row = repo.get_for_org(org_id, _INTERNAL_CONFLUENCE_PLUGIN_ID)

            products = {}
            if jira_row:
                products["jira"] = jira_row.status == "connected"
            if conf_row:
                products["confluence"] = conf_row.status == "connected"

            return {
                "connected": row.status == "connected",
                "status": row.status,
                "integration_identifier": row.integration_identifier,
                "connected_at": row.connected_at.isoformat() if row.connected_at else None,
                "credential_status": row.credential_status,
                "connected_products": products,
            }

    def _lookup_installer_org(self, atlassian_account_id: str) -> Optional[int]:
        """Find the org whose admin has this Atlassian account linked via OAuth.

        Queries ``auth_accounts`` for a matching Atlassian provider account and
        returns the first active org_id for that user.  Returns None when no
        auth_accounts entry exists (e.g. the admin has not connected their
        Atlassian OAuth on this platform).
        """
        from sqlalchemy import text

        with get_db_session() as session:
            row = session.execute(
                text(
                    """
                    SELECT om.organization_id
                    FROM auth_accounts aa
                    JOIN org_members om
                      ON om.user_id = aa.user_id AND om.is_active = TRUE
                    WHERE aa.provider = 'atlassian'
                      AND aa.provider_user_id = :account_id
                    ORDER BY om.organization_id
                    LIMIT 1
                    """
                ),
                {"account_id": atlassian_account_id},
            ).fetchone()
        return row[0] if row else None

    def _lookup_unlinked_org(self) -> Optional[int]:
        """Fallback auto-link: return the single org that has no Forge connection.

        When the installer's Atlassian account is not in ``auth_accounts`` we
        still want to auto-link rather than park the installation in the
        pending queue.  We can safely do this when exactly ONE active org
        exists on the platform that does not yet have an Atlassian Forge
        connection — typical for single-tenant or early-setup scenarios.

        Returns None if zero or more than one candidate orgs are found (to
        avoid guessing wrong in multi-tenant setups).
        """
        from sqlalchemy import text

        with get_db_session() as session:
            rows = session.execute(
                text(
                    """
                    SELECT o.id
                    FROM organizations o
                    WHERE o.id != 0
                      AND NOT EXISTS (
                        SELECT 1 FROM plugin_configs pc
                        WHERE pc.plugin_id = :pid
                          AND pc.org_id = o.id
                          AND pc.status = 'connected'
                      )
                    ORDER BY o.id
                    """
                ),
                {"pid": self.plugin_id},
            ).fetchall()
        if len(rows) == 1:
            return rows[0][0]
        return None

    def _maybe_upgrade_api_base_url(self, org_id: int, new_api_url: str) -> None:
        """Upgrade stored api_base_url to a Jira site URL if it's more readable.

        Atlassian Confluence events use ``api.atlassian.com/ex/confluence/{id}``
        while Jira events use the human-readable ``https://{site}.atlassian.net``.
        When we first receive a Jira event we opportunistically upgrade the stored
        URL so the UI can display the actual site name.
        """
        if not new_api_url or ".atlassian.net" not in new_api_url:
            return
        try:
            with get_db_session() as session:
                repo = PluginConfigRepository(session)
                row = repo.get_for_org(org_id, self.plugin_id)
                if not row or not row.provider_data:
                    return
                stored_url = row.provider_data.get("api_base_url", "")
                if ".atlassian.net" in stored_url:
                    # Already have a good URL — nothing to do
                    return
                # Upgrade: update api_base_url and rebuild the installations entry
                # The Jira URL encodes the site name directly (e.g. cognitivtrust.atlassian.net)
                installation_id = row.provider_data.get("forge_installation_id", "")
                new_entry = self._forge_installation_entry(installation_id, new_api_url)
                row.provider_data["api_base_url"] = new_api_url
                row.provider_data["installations"] = [new_entry]
                # Also store the extracted site_name at top level for convenience
                extracted = self._site_name_from_url(new_api_url)
                if extracted:
                    row.provider_data["site_name"] = extracted
                import json as _json

                session.execute(
                    __import__("sqlalchemy").text(
                        "UPDATE plugin_configs SET provider_data = :pd WHERE plugin_id = :pid AND org_id = :oid"
                    ),
                    {"pd": _json.dumps(row.provider_data), "pid": self.plugin_id, "oid": org_id},
                )
                session.commit()
                logger.info(
                    "atlassian_forge upgraded api_base_url org_id=%s to %s",
                    org_id,
                    new_api_url,
                )
                # Also update sibling internal plugins
                for sub_id in ("atlassian_forge_jira", "atlassian_forge_confluence"):
                    sub_row = repo.get_for_org(org_id, sub_id)
                    if sub_row and sub_row.provider_data:
                        sub_row.provider_data["api_base_url"] = new_api_url
                        session.execute(
                            __import__("sqlalchemy").text(
                                "UPDATE plugin_configs SET provider_data = :pd WHERE plugin_id = :pid AND org_id = :oid"
                            ),
                            {"pd": _json.dumps(sub_row.provider_data), "pid": sub_id, "oid": org_id},
                        )
                session.commit()
        except Exception as exc:
            logger.debug("atlassian_forge _maybe_upgrade_api_base_url error: %s", exc)

    def _store_connecting_org_intent(self, org_id: int) -> None:
        """Record that *org_id* just clicked "Install Forge App on Atlassian".

        Stored as a lightweight entry in the org_id=0 pending row so that the
        next incoming lifecycle event can auto-link to the correct org even when
        there are multiple orgs and no Atlassian OAuth account match.  The marker
        expires after 30 minutes (3600 s would be too long; 1800 s is reasonable
        for an install flow).
        """
        import time

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            existing = repo.get_for_org(0, self.plugin_id)
            pd: dict = {}
            if existing and existing.provider_data:
                pd = dict(existing.provider_data)
            pd["connecting_org_intent"] = {
                "org_id": org_id,
                "expires_at": int(time.time()) + 1800,
            }
            repo.upsert_connection(
                org_id=0,
                plugin_id=self.plugin_id,
                category=self.category.value,
                credential_type=self.credential_policy.credential_type.value,
                provider_data=pd,
            )

    def _consume_connecting_org_intent(self) -> Optional[int]:
        """Read and clear the connect-intent marker. Returns org_id or None."""
        import time

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            existing = repo.get_for_org(0, self.plugin_id)
            if not existing or not existing.provider_data:
                return None
            intent = existing.provider_data.get("connecting_org_intent")
            if not intent:
                return None
            if intent.get("expires_at", 0) < int(time.time()):
                return None  # expired
            org_id = intent.get("org_id")
            # Clear the marker so it isn't reused
            pd = dict(existing.provider_data)
            pd.pop("connecting_org_intent", None)
            import json as _json

            session.execute(
                __import__("sqlalchemy").text(
                    "UPDATE plugin_configs SET provider_data = :pd WHERE plugin_id = :pid AND org_id = 0"
                ),
                {"pd": _json.dumps(pd), "pid": self.plugin_id},
            )
            session.commit()
            return org_id

    # ── Connect ───────────────────────────────────────────────────────

    async def connect(
        self,
        org_id: int,
        config: dict,
        *,
        user: Optional[dict] = None,
    ) -> dict:
        """Connect an org to Atlassian products.

        Dispatches based on DEPLOYMENT_MODE: on_prem → Data Center PAT form;
        cloud → Forge app install.
        """
        settings = get_settings()
        if settings.is_on_prem:
            return await self._connect_data_center(org_id, config, user=user)
        else:
            return await self._connect_cloud_forge(org_id, config, user=user)

    def get_app_manage_url(self, installation: dict) -> Optional[str]:
        """Return the Atlassian admin apps URL for a linked Forge installation."""
        api_base_url = installation.get("api_base_url") or installation.get("account_url", "")
        if api_base_url and ".atlassian.net" in api_base_url:
            # Jira-style URL: https://{site}.atlassian.net
            base = "/".join(api_base_url.rstrip("/").split("/")[:3])
            return f"{base}/admin/manage-apps"
        # Confluence API URL or unknown — link to Developer Console
        return "https://developer.atlassian.com/console/myapps"

    @staticmethod
    def _site_name_from_url(api_base_url: str) -> str:
        """Extract a human-readable site name from an Atlassian API base URL."""
        if not api_base_url:
            return ""
        # Best case: https://{site}.atlassian.net → site
        m = re.search(r"https?://([^./]+)\.atlassian\.net", api_base_url)
        if m:
            return m.group(1)
        # Jira gateway: https://api.atlassian.com/ex/jira/{cloud-id} → cloud-id prefix
        m = re.search(r"/ex/jira/([0-9a-f]{8})[0-9a-f-]*", api_base_url)
        if m:
            return f"atlassian-{m.group(1)}"
        # Confluence gateway: https://api.atlassian.com/ex/confluence/{cloud-id}
        m = re.search(r"/ex/confluence/([0-9a-f]{8})[0-9a-f-]*", api_base_url)
        if m:
            return f"atlassian-{m.group(1)}"
        return ""

    @staticmethod
    async def _fetch_site_name(api_base_url: str, system_token: str = "") -> str:
        """Resolve the human-readable Atlassian site hostname (e.g. 'mycorp.atlassian.net').

        Strategy:
        1. Unauthenticated GET /rest/api/3/serverInfo — works for any Jira Cloud
           tenant without requiring a token. Returns the canonical ``baseUrl``.
        2. Authenticated GET /serverInfo with ``appSystemToken`` as fallback.
        Falls back silently if both approaches fail.
        """
        if not api_base_url:
            return ""
        m = re.search(r"/ex/(?:jira|confluence)/([0-9a-f-]+)", api_base_url)
        cloud_id = m.group(1) if m else ""
        if not cloud_id:
            return ""
        jira_info_url = f"https://api.atlassian.com/ex/jira/{cloud_id}/rest/api/3/serverInfo"

        def _extract_hostname(resp_json: dict) -> str:
            base_url = resp_json.get("baseUrl", "")
            mm = re.search(r"https?://([^/]+\.atlassian\.net)", base_url)
            return mm.group(1) if mm else ""

        try:
            async with httpx.AsyncClient(timeout=8) as client:
                # Attempt 1: unauthenticated (works for all Jira Cloud tenants)
                resp = await client.get(jira_info_url, headers={"Accept": "application/json"})
                if resp.status_code == 200:
                    name = _extract_hostname(resp.json())
                    if name:
                        return name

                # Attempt 2: authenticated with appSystemToken
                if system_token:
                    resp = await client.get(
                        jira_info_url,
                        headers={
                            "Authorization": f"Bearer {system_token}",
                            "Accept": "application/json",
                        },
                    )
                    if resp.status_code == 200:
                        return _extract_hostname(resp.json())
        except Exception:
            pass
        return ""

    @classmethod
    def _forge_installation_entry(
        cls,
        installation_id: str,
        api_base_url: str,
        products: Optional[list] = None,
        site_name: str = "",
    ) -> dict:
        """Build a standard ``installations[]`` entry for a Forge connection.

        The standard format (shared with GitHub) lets the generic
        ``GET /{plugin_id}/installations`` route surface the linked site
        in the UI without plugin-specific code in the route.
        """
        resolved_name = site_name or cls._site_name_from_url(api_base_url)
        # Build a clean account_url from the site name
        if resolved_name and resolved_name.endswith(".atlassian.net"):
            # Full hostname like "mycorp.atlassian.net" → use directly
            account_url = f"https://{resolved_name}"
        elif resolved_name and "." not in resolved_name:
            # Short subdomain like "mycorp" → append suffix
            account_url = f"https://{resolved_name}.atlassian.net"
        elif api_base_url and ".atlassian.net" in api_base_url:
            account_url = "/".join(api_base_url.rstrip("/").split("/")[:3])
        else:
            account_url = api_base_url

        entry: dict = {
            "installation_id": installation_id,
            "account_login": resolved_name or "atlassian-site",
            "account_url": account_url,
            "api_base_url": api_base_url,
            "account_type": "AtlassianSite",
            "status": "active",
        }
        if products:
            entry["installed_products"] = [p.lower() for p in products]
        return entry

    async def _connect_cloud_forge(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Link a pending Forge installation to this org.

        Re-connect path: when called with no ``installation_id`` (e.g. the user
        clicked "Connect" after previously unlinking without uninstalling the
        Forge app from Atlassian), we check whether this org already has a
        disconnected row with valid Forge credentials.  If found we re-activate
        that connection immediately without sending the user through Atlassian
        again.  Otherwise we return ``status=requires_install`` so the caller
        can redirect the user to the Atlassian install page.
        """
        installation_id = config.get("installation_id") or config.get("forge_installation_id")

        if not installation_id:
            # --- Re-connect check ---
            # Look for an existing (disconnected) row for this org that has
            # a stored Forge installation ARI.
            existing_installation_id = None
            existing_api_base_url = ""
            existing_products: list = []
            with get_db_session() as session:
                existing_row = PluginConfigRepository(session).get_for_org(org_id, self.plugin_id)
                if existing_row and existing_row.provider_data:
                    existing_installation_id = existing_row.provider_data.get("forge_installation_id")
                    existing_api_base_url = existing_row.provider_data.get("api_base_url", "")
                    existing_products = existing_row.provider_data.get("installed_products") or []

            if existing_installation_id:
                logger.info(
                    "atlassian_forge reconnect: reusing existing installation org_id=%s installation_id=%s",
                    org_id,
                    existing_installation_id,
                )
                # Re-use stored credentials; treat as a fresh link.
                return await self._connect_cloud_forge(
                    org_id,
                    {
                        "installation_id": existing_installation_id,
                        "api_base_url": existing_api_base_url,
                        "products": existing_products,
                    },
                    user=user,
                )

            # No stored credentials either — the user must go through Atlassian.
            # Store an intent marker so the incoming lifecycle webhook can auto-link
            # to this org even when there are multiple orgs on the platform.
            self._store_connecting_org_intent(org_id)
            install_url = self.get_app_install_url()
            return {
                "status": "requires_install",
                "install_url": install_url,
                "message": "No existing Forge installation found. Please install the Forge app on Atlassian first.",
            }

        api_base_url = config.get("api_base_url", "")

        # Determine which Atlassian products are installed from the lifecycle payload.
        # Normalise to lowercase strings, e.g. ["jira", "confluence"].
        raw_products = config.get("products") or []
        if isinstance(raw_products, str):
            raw_products = [p.strip().lower() for p in raw_products.split(",") if p.strip()]
        elif isinstance(raw_products, list):
            raw_products = [str(p).lower() for p in raw_products]
        new_products = raw_products
        if not new_products:
            if "/ex/jira/" in api_base_url:
                new_products = ["jira"]
            elif "/ex/confluence/" in api_base_url:
                new_products = ["confluence"]

        # Merge with any products already stored for this org — Atlassian sends a
        # separate lifecycle event per product (Jira and Confluence are separate
        # installations).  Without merging the second event would overwrite the
        # first and disconnect the earlier product.
        existing_provider_data: dict = {}
        with get_db_session() as _sess:
            _existing = PluginConfigRepository(_sess).get_for_org(org_id, self.plugin_id)
            _stored = []
            if _existing and _existing.provider_data:
                existing_provider_data = dict(_existing.provider_data)
                _stored = existing_provider_data.get("installed_products") or []
        merged_products = sorted(set(new_products) | {p.lower() for p in _stored})
        installed_products = merged_products or new_products

        site_name = config.get("site_name", "")
        # If site_name wasn't supplied by the caller, fetch it now.
        # The unauthenticated serverInfo endpoint works without a token.
        if not site_name and api_base_url:
            try:
                site_name = await self._fetch_site_name(api_base_url)
            except Exception:
                pass

        install_entry = self._forge_installation_entry(
            installation_id, api_base_url, products=new_products, site_name=site_name
        )
        existing_installations = list(existing_provider_data.get("installations") or [])
        merged_installations = [
            entry for entry in existing_installations if entry.get("installation_id") != installation_id
        ]
        merged_installations.append(install_entry)
        product_installations = dict(existing_provider_data.get("product_installations") or {})
        product_api_base_urls = dict(existing_provider_data.get("product_api_base_urls") or {})
        product_installation_entries = dict(existing_provider_data.get("product_installation_entries") or {})
        for product in new_products:
            product_installations[product] = installation_id
            product_api_base_urls[product] = api_base_url
            product_installation_entries[product] = install_entry
        _cloud_id_match = re.search(r"/ex/(?:jira|confluence)/([^/]+)", api_base_url)
        cloud_id = _cloud_id_match.group(1) if _cloud_id_match else existing_provider_data.get("cloud_id", "")
        provider_data = {
            "deployment_type": "cloud_forge",
            "forge_installation_id": installation_id,
            "api_base_url": api_base_url,
            "cloud_id": cloud_id,
            "site_name": site_name,
            "linked_installation_id": installation_id,
            "auth_mode": "forge",
            "installed_products": installed_products,
            "product_installations": product_installations,
            "product_api_base_urls": product_api_base_urls,
            "product_installation_entries": product_installation_entries,
            # Standard format so GET /installations route shows the Atlassian site
            "installations": merged_installations,
        }

        self.persist_connection(
            org_id,
            access_token=config.get("access_token"),
            integration_identifier=f"forge:{installation_id}",
            provider_data=provider_data,
            config={"deployment_type": "cloud_forge"},
            connected_by=user.get("id") if user else None,
        )

        # Sync only the internal plugins for products that are actually installed.
        # When installed_products is empty (legacy / unknown) we connect both.
        self._sync_internal_plugins(
            org_id,
            status="connected",
            provider_data=provider_data,
            access_token=config.get("access_token"),
            connected_by=user.get("id") if user else None,
            installed_products=installed_products,
        )

        logger.info(
            "atlassian_forge cloud_forge connected org_id=%s installation_id=%s",
            org_id,
            installation_id,
        )
        return {
            "status": "connected",
            "deployment_type": "cloud_forge",
            "installation_id": installation_id,
        }

    async def _connect_cloud_oauth(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect via OAuth 2.0 service account (access_token from OAuth callback)."""
        access_token = config.get("access_token")
        refresh_token = config.get("refresh_token")
        if not access_token:
            return {"status": "error", "error": "access_token is required for cloud_oauth mode"}

        # Fetch accessible resources to get site info
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    _ATLASSIAN_ACCESSIBLE_RESOURCES,
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                resp.raise_for_status()
                resources = resp.json()
        except httpx.HTTPError as exc:
            logger.warning("atlassian_forge oauth accessible_resources failed: %s", exc)
            resources = []

        site_info = {}
        if resources:
            site_info = {
                "cloud_id": resources[0].get("id"),
                "site_url": resources[0].get("url"),
                "site_name": resources[0].get("name"),
                "scopes": resources[0].get("scopes", []),
            }

        provider_data = {
            "deployment_type": "cloud_oauth",
            "auth_mode": "oauth",
            **site_info,
        }

        self.persist_connection(
            org_id,
            access_token=access_token,
            refresh_token=refresh_token,
            token_scope=config.get("scopes"),
            integration_identifier=site_info.get("site_url") or "atlassian_cloud_oauth",
            provider_data=provider_data,
            config={"deployment_type": "cloud_oauth"},
            connected_by=user.get("id") if user else None,
        )

        self._sync_internal_plugins(
            org_id,
            status="connected",
            provider_data=provider_data,
            access_token=access_token,
            refresh_token=refresh_token,
            connected_by=user.get("id") if user else None,
        )

        return {
            "status": "connected",
            "deployment_type": "cloud_oauth",
            "site_url": site_info.get("site_url"),
        }

    async def _connect_data_center(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect to Jira/Confluence Data Center using a PAT."""
        instance_url = (config.get("instance_url") or "").rstrip("/")
        pat = config.get("pat")
        products = config.get("products", "both")
        default_project_key = config.get("default_project_key", "")
        default_space_key = config.get("default_space_key", "")

        if not instance_url:
            return {"status": "error", "error": "instance_url is required for data_center mode"}
        if not pat:
            return {"status": "error", "error": "pat is required for data_center mode"}

        # Validate PAT via a lightweight API call
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    f"{instance_url}/rest/api/2/myself",
                    headers={"Authorization": f"Bearer {pat}", "Accept": "application/json"},
                )
                resp.raise_for_status()
                myself = resp.json()
        except httpx.HTTPStatusError as exc:
            return {
                "status": "error",
                "error": f"PAT validation failed: HTTP {exc.response.status_code}. Check the instance URL and PAT.",
            }
        except httpx.HTTPError as exc:
            return {
                "status": "error",
                "error": f"Cannot reach {instance_url}: {exc}",
            }

        display_name = myself.get("displayName") or myself.get("name") or "Service Account"
        provider_data = {
            "deployment_type": "data_center",
            "auth_mode": "pat",
            "instance_url": instance_url,
            "products": products,
            "default_project_key": default_project_key,
            "default_space_key": default_space_key,
        }

        self._save_secret_config(
            org_id,
            secrets={"pat": pat},
            public={
                "instance_url": instance_url,
                "products": products,
                "default_project_key": default_project_key,
                "default_space_key": default_space_key,
            },
            status="connected",
        )

        self.persist_connection(
            org_id,
            access_token=pat,
            integration_identifier=instance_url,
            provider_data=provider_data,
            config={"deployment_type": "data_center", "instance_url": instance_url},
            connected_by=user.get("id") if user else None,
        )

        self._sync_internal_plugins(
            org_id,
            status="connected",
            provider_data=provider_data,
            access_token=pat,
            connected_by=user.get("id") if user else None,
        )

        logger.info(
            "atlassian_forge data_center connected org_id=%s instance=%s user=%s",
            org_id,
            instance_url,
            display_name,
        )
        return {
            "status": "connected",
            "integration_identifier": instance_url,
            "deployment_mode": "on_prem",
            "connected_user": display_name,
        }

    # ── OAuth helpers ─────────────────────────────────────────────────

    async def exchange_oauth_code(self, code: str, callback_url: str) -> dict:
        """Exchange OAuth code for tokens (called by the generic OAuth callback)."""
        settings = get_settings()
        client_id = settings.ATLASSIAN_CLIENT_ID
        client_secret = settings.ATLASSIAN_CLIENT_SECRET

        if not client_id or not client_secret:
            raise ValueError("ATLASSIAN_CLIENT_ID and ATLASSIAN_CLIENT_SECRET must be configured for OAuth mode.")

        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                _ATLASSIAN_TOKEN_URL,
                json={
                    "grant_type": "authorization_code",
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "redirect_uri": callback_url,
                },
            )
            resp.raise_for_status()
            return resp.json()

    def get_oauth_authorize_url(self, org_id: int, redirect_uri: str) -> str:
        """Build the Atlassian OAuth authorization URL."""
        settings = get_settings()
        import json
        from urllib.parse import urlencode

        state = json.dumps({"org_id": org_id, "flow": "integration", "plugin_id": self.plugin_id})
        params = urlencode(
            {
                "audience": "api.atlassian.com",
                "client_id": settings.ATLASSIAN_CLIENT_ID,
                "scope": _CLOUD_SCOPES,
                "redirect_uri": redirect_uri,
                "state": state,
                "response_type": "code",
                "prompt": "consent",
            }
        )
        return f"https://auth.atlassian.com/authorize?{params}"

    # ── Disconnect ────────────────────────────────────────────────────

    async def disconnect(self, org_id: int, **_kwargs) -> dict:
        """Disconnect Forge from the org and clean up internal plugin rows.

        Forge apps cannot be uninstalled remotely via API — the Atlassian admin
        must uninstall from within the Atlassian site.  This method:
          1. Removes the platform-side connection (plugin_configs row → disconnected).
          2. Evicts cached tokens.
          3. Returns the Atlassian admin URL so the caller can surface it in the UI.
        """
        # Capture the Atlassian admin uninstall URL before clearing the config.
        atlassian_uninstall_url: Optional[str] = None
        row = self._get_plugin_config(org_id)
        if row:
            installation_id = self._extract_installation_id(row)
            if installation_id:
                self._token_manager.evict(installation_id)
            pd = row.provider_data or {}
            insts = pd.get("installations") or []
            if insts:
                atlassian_uninstall_url = self.get_app_manage_url(insts[0])
            elif pd.get("api_base_url", ""):
                atlassian_uninstall_url = self.get_app_manage_url({"api_base_url": pd["api_base_url"]})

        self.persist_disconnection(org_id)

        with get_db_session() as session:
            repo = PluginConfigRepository(session)
            repo.mark_disconnected(org_id, _INTERNAL_JIRA_PLUGIN_ID)
            repo.mark_disconnected(org_id, _INTERNAL_CONFLUENCE_PLUGIN_ID)

        logger.info("atlassian_forge disconnected org_id=%s", org_id)

        # Return metadata so the API layer can pass the uninstall URL to the UI.
        return {
            "status": "disconnected",
            "atlassian_uninstall_url": atlassian_uninstall_url or "https://developer.atlassian.com/console/myapps",
            "note": "Platform connection removed. To fully remove the Forge app, visit the Atlassian admin page linked above.",
        }

    # ── Health check ──────────────────────────────────────────────────

    async def health_check(self, org_id: int) -> dict:
        """Validate the current connection is healthy."""
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return {"healthy": False, "reason": "not_connected"}

        provider = row.provider_data or {}
        auth_mode = provider.get("auth_mode") or provider.get("deployment_type", "")

        if auth_mode == "forge":
            installation_id = provider.get("forge_installation_id")
            if not installation_id:
                return {"healthy": False, "reason": "no_installation_id"}
            token = self._get_token_with_db_fallback(installation_id, row)
            if not token:
                return {
                    "healthy": False,
                    "reason": "token_cache_empty",
                    "note": "Token will refresh on next Forge event or heartbeat.",
                    "production_ready": False,
                }
            return {
                "healthy": True,
                "auth_mode": "forge",
                "installation_id": installation_id,
                "production_ready": True,
            }

        if auth_mode == "oauth":
            token = row.access_token
            if not token:
                return {"healthy": False, "reason": "no_token"}
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.get(
                        _ATLASSIAN_ACCESSIBLE_RESOURCES,
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    resp.raise_for_status()
                return {"healthy": True, "auth_mode": "oauth"}
            except httpx.HTTPError as exc:
                return {"healthy": False, "reason": "api_error", "detail": str(exc)}

        if auth_mode == "pat":
            instance_url = provider.get("instance_url", "")
            pat = row.access_token
            if not pat or not instance_url:
                return {"healthy": False, "reason": "missing_credentials"}
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.get(
                        f"{instance_url}/rest/api/2/myself",
                        headers={"Authorization": f"Bearer {pat}"},
                    )
                    resp.raise_for_status()
                return {"healthy": True, "auth_mode": "pat", "instance_url": instance_url}
            except httpx.HTTPError as exc:
                return {"healthy": False, "reason": "api_error", "detail": str(exc)}

        return {"healthy": False, "reason": "unknown_auth_mode"}

    # ── Mode-driven helpers ───────────────────────────────────────────

    async def test_connection(self, org_id: int) -> dict:
        """Test whether the current connection is reachable.

        On-prem: validates PAT via ``/rest/api/2/myself``.
        Cloud: delegates to ``health_check``.
        """
        import datetime

        checked_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        try:
            if get_settings().is_on_prem:
                byo = self._load_secret_config(org_id)
                instance_url = byo.get("instance_url", "").rstrip("/")
                pat = byo.get("pat")
                if not instance_url or not pat:
                    return {
                        "ok": False,
                        "checked_at": checked_at,
                        "details": "Not configured (missing instance_url or PAT)",
                    }
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.get(
                        f"{instance_url}/rest/api/2/myself",
                        headers={"Authorization": f"Bearer {pat}", "Accept": "application/json"},
                    )
                resp.raise_for_status()
                data = resp.json()
                return {
                    "ok": True,
                    "checked_at": checked_at,
                    "details": f"Authenticated as {data.get('displayName', data.get('name', ''))}",
                }
            else:
                result = await self.health_check(org_id)
                return {
                    "ok": result.get("healthy", False),
                    "checked_at": checked_at,
                    "details": result.get("status", result.get("reason", "")),
                }
        except Exception as exc:
            return {"ok": False, "checked_at": checked_at, "details": str(exc)}

    async def get_setup_assets(self, org_id: int, params: dict) -> dict:
        """Return setup assets for the current deployment mode.

        On-prem: returns webhook URL and PAT setup instructions.
        Cloud: returns empty dict (Forge install URL is surfaced separately).
        """
        settings = get_settings()
        if not settings.is_on_prem:
            return {}
        webhook_url = f"{settings.BACKEND_URL}/v1/plugins/atlassian_forge/webhooks/{org_id}"
        return {
            "webhook_url": webhook_url,
            "pat_instructions": [
                "In Jira: Profile menu → Personal Access Tokens → Create token",
                "In Confluence: Profile menu → Personal Access Tokens → Create token",
                "Use a dedicated service account for security",
            ],
        }

    # ── Credential lifecycle ──────────────────────────────────────────

    async def ensure_credential_valid(self, org_id: int) -> CredentialResult:
        """Return valid credential for the current auth mode."""
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return CredentialResult(valid=False, error="not_connected")

        provider = row.provider_data or {}
        auth_mode = provider.get("auth_mode") or provider.get("deployment_type", "")

        if auth_mode == "forge":
            installation_id = provider.get("forge_installation_id")
            if not installation_id:
                return CredentialResult(valid=False, error="no_installation_id")
            token = self._get_token_with_db_fallback(installation_id, row)
            if not token:
                return CredentialResult(
                    valid=True,
                    access_token=None,
                    extras={"note": "awaiting_next_forge_invocation"},
                )
            return CredentialResult(valid=True, access_token=token)

        # OAuth and PAT modes fall back to base class (reads from DB)
        return await super().ensure_credential_valid(org_id)

    # ── Internal helpers ──────────────────────────────────────────────

    def _extract_installation_id(self, row) -> Optional[str]:
        """Return the Forge installation ID from a plugin config row.

        Reads from ``provider_data["forge_installation_id"]`` when provider_data
        is a real dict (production path).  Falls back to direct attribute access
        for test doubles that set the attribute directly on a mock row.
        """
        provider = row.provider_data
        if isinstance(provider, dict):
            return provider.get("forge_installation_id")
        return getattr(row, "forge_installation_id", None)

    def _persist_system_token(self, installation_id: str, system_token: str) -> None:
        """Write the appSystemToken to plugin_configs.access_token for all rows
        that belong to this installation.  This lets the platform recover after
        a process restart without waiting for the next Forge heartbeat.

        Errors are swallowed — token persistence is best-effort.  The in-memory
        cache is always the primary source; DB is only the fallback.
        """
        try:
            from sqlalchemy import text as _text

            with get_db_session() as session:
                session.execute(
                    _text(
                        """
                        UPDATE plugin_configs
                        SET access_token = :tok
                        WHERE (
                                provider_data->>'forge_installation_id' = :iid
                            OR  provider_data->>'linked_installation_id' = :iid
                            )
                          AND status = 'connected'
                        """
                    ),
                    {"tok": system_token, "iid": installation_id},
                )
                session.commit()
        except Exception as exc:
            logger.debug("forge_persist_system_token failed installation_id=%s: %s", installation_id, exc)

    def _get_token_with_db_fallback(self, installation_id: str, row) -> Optional[str]:
        """Return the appSystemToken from the in-memory cache, falling back to
        the persisted value in ``plugin_configs.access_token``.

        When the cache is cold (e.g. after a restart) this avoids a hard
        "No token available" error until the next Forge event warms the cache.
        """
        token = self._token_manager.get_token(installation_id)
        if token:
            return token
        # DB fallback
        db_token = getattr(row, "access_token", None)
        if db_token:
            # Re-warm the in-memory cache so subsequent calls are fast
            self._token_manager.store_token(installation_id, db_token)
            logger.debug(
                "forge_token_db_fallback installation_id=%s — warmed cache from DB",
                installation_id,
            )
        return db_token

    def _lookup_by_installation_id(self, repo, installation_id: str):
        """Find a connected plugin row by Forge installation ID.

        Uses the generic ``get_by_provider_data`` method which searches the
        ``provider_data`` JSON field.  Falls back to the legacy
        ``get_by_forge_installation`` method if the repo exposes it (used by
        test doubles that configure that method directly on a mock object).
        """
        legacy = getattr(repo, "get_by_forge_installation", None)
        if callable(legacy):
            return legacy(installation_id, plugin_id=self.plugin_id)
        return repo.get_by_provider_data(self.plugin_id, "forge_installation_id", installation_id)

    def _sync_internal_plugins(
        self,
        org_id: int,
        status: str,
        provider_data: dict,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        connected_by: Optional[int] = None,
        installed_products: Optional[list] = None,
    ) -> None:
        """Upsert plugin_configs rows for the internal Jira and Confluence plugins.

        This lets the platform discover connected ticket/KB plugins by
        category lookup without requiring the user to set up each product
        separately.

        ``installed_products`` (e.g. ``["jira", "confluence"]``) comes from the
        Forge lifecycle payload.  When empty/None we fall back to the legacy
        ``provider_data.products`` field and finally default to enabling both.
        """
        # Resolve which products to sync.
        # Priority: explicit installed_products arg → provider_data["installed_products"]
        # → provider_data["products"] legacy → default "both".
        effective_products: list[str]
        if installed_products:
            effective_products = [p.lower() for p in installed_products]
        else:
            stored = provider_data.get("installed_products") or []
            if stored:
                effective_products = [p.lower() for p in stored]
            else:
                legacy = provider_data.get("products", "both")
                effective_products = ["jira", "confluence"] if legacy == "both" else [legacy.lower()]

        cred_type = self.credential_policy.credential_type.value

        with get_db_session() as session:
            repo = PluginConfigRepository(session)

            if "jira" in effective_products:
                if status == "connected":
                    jira_provider_data = self._provider_data_for_product(provider_data, "jira")
                    repo.upsert_connection(
                        org_id=org_id,
                        plugin_id=_INTERNAL_JIRA_PLUGIN_ID,
                        category="ticket_orchestration",
                        credential_type=cred_type,
                        access_token=access_token,
                        refresh_token=refresh_token,
                        provider_data=jira_provider_data,
                        connected_by=connected_by,
                    )
                else:
                    repo.mark_disconnected(org_id, _INTERNAL_JIRA_PLUGIN_ID)
            else:
                # Product not installed — ensure internal plugin is marked disconnected
                repo.mark_disconnected(org_id, _INTERNAL_JIRA_PLUGIN_ID)

            if "confluence" in effective_products:
                if status == "connected":
                    confluence_provider_data = self._provider_data_for_product(provider_data, "confluence")
                    repo.upsert_connection(
                        org_id=org_id,
                        plugin_id=_INTERNAL_CONFLUENCE_PLUGIN_ID,
                        category="knowledge_base",
                        credential_type=cred_type,
                        access_token=access_token,
                        refresh_token=refresh_token,
                        provider_data=confluence_provider_data,
                        connected_by=connected_by,
                    )
                else:
                    repo.mark_disconnected(org_id, _INTERNAL_CONFLUENCE_PLUGIN_ID)
            else:
                repo.mark_disconnected(org_id, _INTERNAL_CONFLUENCE_PLUGIN_ID)

        if status == "connected":
            _enqueue_internal_brain_backfills(org_id, effective_products)

    @staticmethod
    def _provider_data_for_product(provider_data: dict, product: str) -> dict:
        """Return provider data pinned to a product-specific Forge installation."""
        data = dict(provider_data)
        installation_id = (provider_data.get("product_installations") or {}).get(product)
        api_base_url = (provider_data.get("product_api_base_urls") or {}).get(product)
        install_entry = (provider_data.get("product_installation_entries") or {}).get(product)
        if installation_id:
            data["forge_installation_id"] = installation_id
            data["linked_installation_id"] = installation_id
        if api_base_url:
            data["api_base_url"] = api_base_url
        if install_entry:
            data["installations"] = [install_entry]
        data["installed_products"] = [product]
        return data


plugin = AtlassianForgePlugin()
