"""Notion knowledge base plugin.

Notion uses OAuth 2.0 (Public Integration) for multi-workspace support.
The API is REST-based (v1) with a block-tree content model.

Key facts:
  • API endpoint:   https://api.notion.com/v1
  • API version:    2022-06-28  (stable) / 2026-03-01 (needed for beta webhooks)
  • Auth:           OAuth 2.0 public integration (Internal integrations are single-workspace)
  • Webhooks:       Beta since March 2026 — limited events, HMAC-SHA256 signed
  • Rate limit:     3 req/sec average; burst allowed
  • Pagination:     start_cursor + has_more (opaque string cursor)
  • Access model:   Notion requires users to SHARE specific pages/databases with the
                    integration; there is no workspace-wide read scope.
  • Token expiry:   Internal tokens never expire; OAuth tokens are long-lived.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import time
from datetime import UTC, datetime
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlencode

import httpx

from core.config import get_settings
from plugins.base import CredentialPolicy
from plugins.categories import CredentialType, PluginCapability, PluginCategory
from plugins.knowledge_base.base_kb import BaseKnowledgeBasePlugin

logger = logging.getLogger(__name__)

NOTION_AUTH_URL = "https://api.notion.com/v1/oauth/authorize"
NOTION_TOKEN_URL = "https://api.notion.com/v1/oauth/token"
NOTION_API_BASE = "https://api.notion.com/v1"
NOTION_API_VERSION = "2022-06-28"
NOTION_WEBHOOK_API_VERSION = "2026-03-01"

# Beta webhook events (March 2026)
WEBHOOK_EVENTS = ["page.created", "page.updated", "page.deleted", "database.row_added"]

_EVENT_MAP: Dict[str, tuple[str, str]] = {
    "page.created": ("page", "created"),
    "page.updated": ("page", "updated"),
    "page.deleted": ("page", "deleted"),
    "database.row_added": ("database", "row_added"),
}


# ── Simple token bucket rate limiter ─────────────────────────────────────────


class _TokenBucket:
    """Thread-safe sliding-window rate limiter: max `rate` tokens per second."""

    def __init__(self, rate: float = 3.0) -> None:
        self._rate = rate
        self._allowance = rate
        self._last_check = time.monotonic()

    async def acquire(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_check
        self._last_check = now
        self._allowance += elapsed * self._rate
        if self._allowance > self._rate:
            self._allowance = self._rate
        if self._allowance < 1.0:
            wait = (1.0 - self._allowance) / self._rate
            await asyncio.sleep(wait)
            self._allowance = 0.0
        else:
            self._allowance -= 1.0


# ── API Client ────────────────────────────────────────────────────────────────


class _NotionApiClient:
    """Async Notion REST v1 client with rate limiting."""

    def __init__(self, access_token: str) -> None:
        self._token = access_token
        self._rl = _TokenBucket(rate=3.0)
        self._headers = {
            "Authorization": f"Bearer {access_token}",
            "Notion-Version": NOTION_API_VERSION,
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        await self._rl.acquire()
        url = f"{NOTION_API_BASE}{path}"
        for attempt in range(3):
            async with httpx.AsyncClient(timeout=30) as client:
                r = await client.request(method, url, headers=self._headers, **kwargs)
            if r.status_code == 429:
                retry_after = float(r.headers.get("Retry-After", "1"))
                logger.warning("notion.rate_limited", extra={"retry_after": retry_after})
                await asyncio.sleep(retry_after)
                continue
            r.raise_for_status()
            return r.json() if r.content else {}
        raise RuntimeError("notion: exceeded retry limit on 429")

    # ── identity ─────────────────────────────────────────────────────

    async def get_me(self) -> dict:
        return await self._request("GET", "/users/me")

    # ── search ───────────────────────────────────────────────────────

    async def search(
        self,
        query: str = "",
        filter_: Optional[dict] = None,
        page_size: int = 25,
    ) -> list:
        results: list = []
        cursor: Optional[str] = None
        while True:
            body: dict = {"page_size": page_size}
            if query:
                body["query"] = query
            if filter_:
                body["filter"] = filter_
            if cursor:
                body["start_cursor"] = cursor
            data = await self._request("POST", "/search", json=body)
            results.extend(data.get("results", []))
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
        return results

    # ── pages ────────────────────────────────────────────────────────

    async def get_page(self, page_id: str) -> dict:
        return await self._request("GET", f"/pages/{page_id}")

    async def create_page(
        self,
        parent: dict,
        properties: dict,
        *,
        children: Optional[list] = None,
    ) -> dict:
        body: dict = {"parent": parent, "properties": properties}
        if children:
            body["children"] = children
        return await self._request("POST", "/pages", json=body)

    async def update_page(self, page_id: str, properties: dict) -> dict:
        return await self._request("PATCH", f"/pages/{page_id}", json={"properties": properties})

    async def archive_page(self, page_id: str) -> dict:
        return await self._request("PATCH", f"/pages/{page_id}", json={"archived": True})

    # ── blocks (page content) ────────────────────────────────────────

    async def get_block_children(self, block_id: str) -> list:
        blocks: list = []
        cursor: Optional[str] = None
        while True:
            params: dict = {"page_size": 100}
            if cursor:
                params["start_cursor"] = cursor
            data = await self._request("GET", f"/blocks/{block_id}/children", params=params)
            blocks.extend(data.get("results", []))
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
        return blocks

    async def append_block_children(self, block_id: str, children: list) -> dict:
        return await self._request(
            "PATCH",
            f"/blocks/{block_id}/children",
            json={"children": children},
        )

    # ── databases ────────────────────────────────────────────────────

    async def query_database(
        self,
        database_id: str,
        filter_: Optional[dict] = None,
        sorts: Optional[list] = None,
        page_size: int = 100,
    ) -> list:
        rows: list = []
        cursor: Optional[str] = None
        while True:
            body: dict = {"page_size": min(page_size, 100)}
            if filter_:
                body["filter"] = filter_
            if sorts:
                body["sorts"] = sorts
            if cursor:
                body["start_cursor"] = cursor
            data = await self._request("POST", f"/databases/{database_id}/query", json=body)
            rows.extend(data.get("results", []))
            if not data.get("has_more"):
                break
            cursor = data.get("next_cursor")
        return rows

    # ── comments ─────────────────────────────────────────────────────

    async def list_comments(self, block_id: str) -> list:
        data = await self._request("GET", "/comments", params={"block_id": block_id})
        return data.get("results", [])

    # ── webhooks (beta) ──────────────────────────────────────────────

    async def create_webhook(self, url: str, events: list) -> dict:
        """Register a webhook subscription (API version 2026-03-01 required)."""
        headers_override = dict(self._headers)
        headers_override["Notion-Version"] = NOTION_WEBHOOK_API_VERSION
        body = {"url": url, "events": events}
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                f"{NOTION_API_BASE}/webhooks",
                headers=headers_override,
                json=body,
            )
            r.raise_for_status()
            return r.json()

    async def delete_webhook(self, webhook_id: str) -> None:
        headers_override = dict(self._headers)
        headers_override["Notion-Version"] = NOTION_WEBHOOK_API_VERSION
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.delete(
                f"{NOTION_API_BASE}/webhooks/{webhook_id}",
                headers=headers_override,
            )
            r.raise_for_status()


# ── OAuth helpers ─────────────────────────────────────────────────────────────


async def _exchange_code(code: str, redirect_uri: str) -> dict:
    settings = get_settings()
    import base64

    creds = base64.b64encode(f"{settings.NOTION_CLIENT_ID}:{settings.NOTION_CLIENT_SECRET}".encode()).decode()
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            NOTION_TOKEN_URL,
            headers={
                "Authorization": f"Basic {creds}",
                "Content-Type": "application/json",
            },
            json={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
        )
        r.raise_for_status()
        return r.json()


# ── Plugin ────────────────────────────────────────────────────────────────────


class NotionPlugin(BaseKnowledgeBasePlugin):
    """Notion Cloud knowledge base plugin — OAuth 2.0 + REST API + beta webhooks."""

    plugin_id = "notion"
    display_name = "Notion"
    category = PluginCategory.KNOWLEDGE_BASE
    icon_url = "/static/plugin-icons/notion.svg"
    color = "#000000"
    description = (
        "Connect Notion workspaces to index security wikis, incident logs, "
        "threat model documents, and compliance runbooks."
    )
    capabilities: Set[PluginCapability] = {
        PluginCapability.OAUTH,
        PluginCapability.WEBHOOKS,
        PluginCapability.FETCH_PAGES,
        PluginCapability.CREATE_PAGES,
        PluginCapability.UPDATE_PAGES,
        PluginCapability.SEARCH_CONTENT,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.OAUTH,
        supports_refresh=False,  # Notion OAuth tokens don't expire by default
        ttl_seconds=None,
        validate_interval=86400,  # Validate once a day
    )
    config_schema: Dict[str, Any] = {
        "type": "object",
        "properties": {
            "default_parent_page_id": {
                "type": "string",
                "description": "Default parent page ID for new pages",
            },
        },
    }

    # ── OAuth install URL ─────────────────────────────────────────────

    def get_oauth_install_url(self, redirect_uri: str, state: str) -> str:
        settings = get_settings()
        params = {
            "client_id": settings.NOTION_CLIENT_ID,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "state": state,
            "owner": "user",
        }
        return f"{NOTION_AUTH_URL}?{urlencode(params)}"

    # ── OAuth code exchange ───────────────────────────────────────────

    async def exchange_oauth_code(self, code: str, redirect_uri: str) -> dict:
        """Exchange an OAuth authorization code for an access token.

        Uses Notion's Basic Auth scheme (base64 client_id:client_secret).
        Returns the full Notion token response including workspace metadata.
        """
        return await _exchange_code(code, redirect_uri)

    # ── connect ───────────────────────────────────────────────────────

    async def connect(self, org_id: int, config: dict, *, user: Optional[dict] = None) -> dict:
        """Connect Notion for an org.

        On-prem: accepts ``{"internal_token": "ntn_..."}`` from the form.
        Cloud (two forms):
        1. Pre-exchanged: ``{"access_token": "...", ...}``
           This is the primary path used by the OAuth callback route, which
           calls ``exchange_oauth_code`` first and then passes the result.
        2. Code flow (backward compat): ``{"code": "...", "redirect_uri": "..."}``
           Exchanges the code in-process.
        """
        if get_settings().is_on_prem:
            return await self._connect_internal_token(org_id, config, user=user)

        settings = get_settings()

        # ── Resolve access_token ──────────────────────────────────────
        access_token = config.get("access_token", "")
        if access_token:
            # Pre-exchanged path: workspace info may be partially available
            workspace_id = config.get("workspace_id", "")
            workspace_name = config.get("workspace_name", "")
            workspace_icon = config.get("workspace_icon", "")
            bot_id = config.get("bot_id", "")
            owner = config.get("owner", {})
        else:
            # Backward-compat: exchange code here
            code = config.get("code", "")
            redirect_uri = config.get("redirect_uri") or settings.NOTION_OAUTH_CALLBACK_URL
            tokens = await _exchange_code(code, redirect_uri)
            access_token = tokens.get("access_token", "")
            workspace_id = tokens.get("workspace_id", "")
            workspace_name = tokens.get("workspace_name", "")
            workspace_icon = tokens.get("workspace_icon", "")
            bot_id = tokens.get("bot_id", "")
            owner = tokens.get("owner", {})

        # Verify token and backfill workspace info if not already set
        api = _NotionApiClient(access_token)
        me = await api.get_me()
        if not bot_id:
            bot_id = me.get("id", "")
        if not workspace_name:
            workspace_name = me.get("bot", {}).get("workspace_name", "") or me.get("name", "") or "Notion"
        if not owner:
            owner = me.get("bot", {}).get("owner", {})

        # Register webhook (beta)
        webhook_url = f"{settings.BACKEND_URL}/v1/plugins/notion/webhooks?org_id={org_id}"
        webhook_ids: list = []
        signing_secret = ""
        try:
            wh = await api.create_webhook(webhook_url, WEBHOOK_EVENTS)
            webhook_ids = [wh.get("id", "")]
            signing_secret = wh.get("signing_secret", "")
        except Exception:
            logger.warning(
                "notion.webhook_registration_failed",
                extra={"org_id": org_id, "note": "Webhook beta may not be enabled yet"},
            )

        result = self.persist_connection(
            org_id,
            access_token=access_token,
            integration_identifier=workspace_name or "Notion",
            config={
                "default_parent_page_id": config.get("default_parent_page_id", ""),
            },
            provider_data={
                "workspace_id": workspace_id,
                "workspace_name": workspace_name,
                "workspace_icon": workspace_icon,
                "bot_id": bot_id,
                "webhook_ids": webhook_ids,
                "signing_secret": signing_secret,
                "connected_user": {
                    "id": owner.get("user", {}).get("id", "") if isinstance(owner, dict) else "",
                    "name": owner.get("user", {}).get("name", "") if isinstance(owner, dict) else "",
                    "type": owner.get("type", "") if isinstance(owner, dict) else "",
                },
            },
            connected_by=user["id"] if user else None,
        )
        logger.info(
            "notion.connected",
            extra={"org_id": org_id, "workspace": workspace_name},
        )
        return {"status": "connected", "workspace": workspace_name, **result}

    async def _connect_internal_token(
        self,
        org_id: int,
        config: dict,
        *,
        user: Optional[dict] = None,
    ) -> dict:
        """Connect Notion using an Internal Integration Token (on-prem mode).

        Accepts ``{"internal_token": "ntn_..."}`` from the on-prem form.
        Internal tokens never expire and work for a single workspace without
        requiring OAuth. Pages/databases must be shared with the integration
        manually in Notion.
        """
        token = (config.get("internal_token") or "").strip()
        if not token:
            return {
                "status": "error",
                "error": "internal_token is required for on-prem Notion connection",
            }

        api = _NotionApiClient(token)
        try:
            me = await api.get_me()
        except Exception as exc:
            return {
                "status": "error",
                "error": f"Could not authenticate with the provided token: {exc}",
            }

        bot_id = me.get("id", "")
        workspace_name = me.get("bot", {}).get("workspace_name", "") or me.get("name", "") or "Notion"
        owner = me.get("bot", {}).get("owner", {})

        result = self.persist_connection(
            org_id,
            access_token=token,
            integration_identifier=workspace_name,
            config={
                "default_parent_page_id": config.get("default_parent_page_id", ""),
            },
            provider_data={
                "auth_mode": "internal_token",
                "workspace_name": workspace_name,
                "bot_id": bot_id,
                "webhook_ids": [],
                "signing_secret": "",
                "connected_user": {
                    "id": owner.get("user", {}).get("id", "") if isinstance(owner, dict) else "",
                    "name": owner.get("user", {}).get("name", "") if isinstance(owner, dict) else "",
                    "type": owner.get("type", "") if isinstance(owner, dict) else "",
                },
            },
            connected_by=user["id"] if user else None,
        )
        logger.info(
            "notion.connected (internal_token mode)",
            extra={"org_id": org_id, "workspace": workspace_name},
        )
        return {
            "status": "connected",
            "workspace": workspace_name,
            "deployment_mode": "on_prem",
            **result,
        }

    # ── disconnect ────────────────────────────────────────────────────

    async def disconnect(self, org_id: int) -> None:
        row = self._get_plugin_config(org_id)
        if row and row.access_token:
            pd = row.provider_data or {}
            api = _NotionApiClient(row.access_token)
            for wh_id in pd.get("webhook_ids", []):
                if wh_id:
                    try:
                        await api.delete_webhook(str(wh_id))
                    except Exception:
                        logger.warning(
                            "notion.webhook_delete_failed",
                            extra={"org_id": org_id, "webhook_id": wh_id},
                        )
        self.persist_disconnection(org_id)
        logger.info("notion.disconnected", extra={"org_id": org_id})

    # ── credential refresh (no-op) ────────────────────────────────────

    async def refresh_credential(self, org_id: int, current: dict) -> Optional[dict]:
        """Notion OAuth tokens do not expire and cannot be refreshed.

        Returns the existing token unchanged so callers treat it as valid.
        """
        token = current.get("access_token") or self.get_stored_token(org_id)
        if token:
            return {"access_token": token}
        return None

    # ── health check ──────────────────────────────────────────────────

    async def health_check(self, org_id: int) -> dict:
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return {"healthy": False, "reason": "not_connected"}
        try:
            # get_stored_token returns the decrypted plaintext token
            token = self.get_stored_token(org_id) or ""
            api = _NotionApiClient(token)
            me = await api.get_me()
            return {
                "healthy": True,
                "bot_id": me.get("id"),
                "workspace": (row.provider_data or {}).get("workspace_name"),
            }
        except httpx.HTTPStatusError as exc:
            return {"healthy": False, "reason": f"api_error:{exc.response.status_code}"}
        except Exception as exc:
            return {"healthy": False, "reason": str(exc)}

    # ── webhook handling ──────────────────────────────────────────────

    def verify_webhook_signature(self, body: bytes, headers: dict) -> tuple[bool, str]:
        # Per-org signing secret; can only be fully verified after org resolution.
        # Route-level check passes here; per-org check happens in handle_webhook.
        sig = headers.get("x-notion-signature", "")
        if not sig:
            return False, "missing_signature"
        return True, "deferred_to_handle"

    def verify_webhook_signature_for_org(self, org_id: int, body: bytes, headers: dict) -> bool:
        row = self._get_plugin_config(org_id)
        if not row:
            return False
        secret = (row.provider_data or {}).get("signing_secret", "")
        if not secret:
            return True  # dev mode
        sig = headers.get("x-notion-signature", "")
        expected = f"sha256={hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}"
        return hmac.compare_digest(expected, sig)

    async def handle_webhook(self, org_id: Optional[int], payload: dict, headers: dict) -> dict:
        event_type_raw = payload.get("type", "")
        category, event_type = _EVENT_MAP.get(event_type_raw, ("unknown", event_type_raw))

        entity = payload.get("entity", {})
        external_id = entity.get("id", "")
        author_id = payload.get("authors", [{}])[0].get("id") if payload.get("authors") else None

        if org_id and category == "page" and external_id:
            try:
                from services.brain_bridge import fork_emit_raw_docs

                fork_emit_raw_docs(
                    {
                        "org_id": org_id,
                        "kind": {
                            "created": "document_created",
                            "updated": "document_updated",
                            "deleted": "document_deleted",
                        }.get(event_type, "document_updated"),
                        "event_time": payload.get("timestamp") or datetime.now(UTC).isoformat(),
                        "actor": str(author_id or "unknown"),
                        "repo": "",
                        "source": "notion",
                        "external_id": str(external_id),
                        "payload": {
                            "title": str(entity.get("title") or entity.get("name") or external_id),
                            "url": entity.get("url"),
                            "summary": None,
                            "authors": [author_id] if author_id else [],
                            "tags": ["notion"],
                            "body_excerpt": None,
                        },
                        "raw": payload,
                    }
                )
            except Exception:
                logger.debug("notion.brain_docs_emit_failed", exc_info=True)

        return {
            "category": category,
            "event_type": event_type,
            "source": "notion",
            "external_id": str(external_id),
            "metadata": {
                "notion_event_type": event_type_raw,
                "page_id": external_id,
                "entity_type": entity.get("type"),
                "workspace_id": payload.get("workspace_id"),
                "author_id": author_id,
            },
        }

    # ── BaseKnowledgeBasePlugin methods ───────────────────────────────

    async def list_spaces(self, org_id: int) -> List[Dict[str, Any]]:
        """Notion has no 'spaces'; returns top-level pages shared with the integration."""
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        results = await api.search(filter_={"property": "object", "value": "page"})
        # Filter only top-level (no parent page)
        top_level = [r for r in results if r.get("parent", {}).get("type") in ("workspace", None)]
        return [
            {
                "id": p.get("id"),
                "name": _extract_title(p),
                "url": p.get("url"),
                "type": "page",
            }
            for p in top_level
        ]

    async def get_page(self, org_id: int, page_id: str) -> Dict[str, Any]:
        row = self._get_plugin_config(org_id)
        if not row:
            raise RuntimeError("Notion not connected")
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        page = await api.get_page(page_id)
        blocks = await api.get_block_children(page_id)
        page["blocks"] = blocks
        return page

    async def search_pages(
        self,
        org_id: int,
        query: str,
        *,
        space_key: Optional[str] = None,  # unused in Notion (no space concept)
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        results = await api.search(
            query=query,
            filter_={"property": "object", "value": "page"},
            page_size=limit,
        )
        return [
            {
                "id": r.get("id"),
                "title": _extract_title(r),
                "url": r.get("url"),
                "last_edited_time": r.get("last_edited_time"),
            }
            for r in results[:limit]
        ]

    async def create_page(
        self,
        org_id: int,
        space_key: str,  # treated as parent_page_id in Notion
        title: str,
        content: str,
        *,
        parent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        row = self._get_plugin_config(org_id)
        if not row:
            raise RuntimeError("Notion not connected")
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")

        parent_page_id = parent_id or space_key or (row.config or {}).get("default_parent_page_id", "")
        if not parent_page_id:
            raise ValueError("parent_id is required for Notion page creation")

        properties = {"title": {"title": [{"type": "text", "text": {"content": title}}]}}
        children = [
            {
                "object": "block",
                "type": "paragraph",
                "paragraph": {"rich_text": [{"type": "text", "text": {"content": content[:2000]}}]},
            }
        ]
        page = await api.create_page(
            parent={"type": "page_id", "page_id": parent_page_id},
            properties=properties,
            children=children,
        )
        await _emit_notion_page_to_brain_async(
            org_id,
            page_id=str(page.get("id") or ""),
            title=title,
            url=page.get("url"),
            body_excerpt=content[:2000],
            event_time=page.get("created_time") or page.get("last_edited_time"),
            kind="document_created",
        )
        return page

    async def update_page(
        self,
        org_id: int,
        page_id: str,
        title: str,
        content: str,
        *,
        version: Optional[int] = None,  # unused in Notion
    ) -> Dict[str, Any]:
        row = self._get_plugin_config(org_id)
        if not row:
            raise RuntimeError("Notion not connected")
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        # Update title via page properties
        properties = {"title": {"title": [{"type": "text", "text": {"content": title}}]}}
        page = await api.update_page(page_id, properties)
        # Append content as new block
        if content:
            await api.append_block_children(
                page_id,
                [
                    {
                        "object": "block",
                        "type": "paragraph",
                        "paragraph": {"rich_text": [{"type": "text", "text": {"content": content[:2000]}}]},
                    }
                ],
            )
        await _emit_notion_page_to_brain_async(
            org_id,
            page_id=page_id,
            title=title,
            url=page.get("url"),
            body_excerpt=content[:2000] if content else None,
            event_time=page.get("last_edited_time"),
            kind="document_updated",
        )
        return page

    async def list_comments(self, org_id: int, page_id: str) -> List[Dict[str, Any]]:
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        return await api.list_comments(page_id)

    async def query_database(self, org_id: int, database_id: str, *, filter_: Optional[dict] = None) -> list:
        """Query a Notion database (beyond what BaseKnowledgeBasePlugin defines)."""
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        return await api.query_database(database_id, filter_=filter_)

    async def search_content(
        self,
        org_id: int,
        query: str,
        *,
        filter_type: Optional[str] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """Search all content shared with the integration.

        Args:
            filter_type: ``"page"`` or ``"database"`` to narrow results.
        """
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        filter_ = None
        if filter_type in ("page", "database"):
            filter_ = {"property": "object", "value": filter_type}
        results = await api.search(query=query, filter_=filter_, page_size=limit)
        return results[:limit]

    async def list_databases(self, org_id: int) -> List[Dict[str, Any]]:
        """List all databases shared with the integration."""
        row = self._get_plugin_config(org_id)
        if not row:
            return []
        await self.ensure_credential_valid(org_id)
        api = _NotionApiClient(row.access_token or "")
        results = await api.search(
            filter_={"property": "object", "value": "database"},
            page_size=100,
        )
        return [
            {
                "id": r.get("id"),
                "title": _extract_title(r),
                "url": r.get("url"),
                "last_edited_time": r.get("last_edited_time"),
            }
            for r in results
        ]


# ── utilities ─────────────────────────────────────────────────────────────────


async def _emit_notion_page_to_brain_async(
    org_id: int,
    *,
    page_id: str,
    title: str,
    url: str | None = None,
    body_excerpt: str | None = None,
    event_time: str | None = None,
    kind: str = "document_updated",
) -> None:
    if not page_id:
        return
    payload = {
        "org_id": org_id,
        "kind": kind,
        "event_time": event_time or datetime.now(UTC).isoformat(),
        "actor": "notion_plugin",
        "repo": "",
        "source": "notion",
        "external_id": page_id,
        "payload": {
            "title": title or page_id,
            "url": url,
            "summary": None,
            "authors": [],
            "tags": ["notion"],
            "body_excerpt": body_excerpt,
        },
        "raw": {"source": "notion_plugin", "page_id": page_id},
    }
    try:
        from services.brain_bridge.client import bridge_producer

        producer = await bridge_producer()
        if producer is not None:
            await producer.send_and_wait("raw.docs", value=payload, key=org_id)
    except Exception:
        logger.debug("notion.brain_docs_emit_failed", exc_info=True)


def _extract_title(page: dict) -> str:
    """Extract plain text title from a Notion page object."""
    props = page.get("properties", {})
    for key in ("title", "Name", "Title"):
        prop = props.get(key, {})
        if prop.get("type") == "title":
            parts = prop.get("title", [])
            return "".join(p.get("plain_text", "") for p in parts)
    return page.get("id", "")


plugin = NotionPlugin()
