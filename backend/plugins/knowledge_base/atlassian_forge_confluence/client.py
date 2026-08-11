"""Confluence REST API client for the Atlassian Forge internal plugin.

Supports three auth modes:
- **forge**: appSystemToken from ForgeTokenManager (bot identity)
- **oauth**: OAuth 2.0 access token
- **pat**: Personal Access Token (Data Center)
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

import httpx

from plugins.platform.atlassian_forge import get_forge_token_manager

logger = logging.getLogger(__name__)

_CLOUD_API_BASE = "https://api.atlassian.com/ex/confluence/{cloud_id}/wiki/rest/api"
_CLOUD_API_V2_BASE = "https://api.atlassian.com/ex/confluence/{cloud_id}/wiki/api/v2"
_DC_API_BASE = "{instance_url}/rest/api"

_CLOUD_ID_RE = re.compile(r"/ex/(?:jira|confluence)/([^/]+)")


def _extract_cloud_id(url: str) -> str:
    """Extract the Atlassian cloud/site ID from an API gateway URL."""
    m = _CLOUD_ID_RE.search(url)
    return m.group(1) if m else ""


class ConfluenceClient:
    """Confluence REST API client with multi-auth support."""

    def __init__(
        self,
        provider_data: Dict[str, Any],
        access_token: Optional[str] = None,
        org_id: Optional[int] = None,
    ) -> None:
        self._provider = provider_data
        self._stored_token = access_token
        self._org_id = org_id
        self._auth_mode = provider_data.get("auth_mode") or provider_data.get("deployment_type", "")
        self._token_manager = get_forge_token_manager()

    def _get_token(self) -> Optional[str]:
        if self._auth_mode == "forge":
            installation_id = self._provider.get("forge_installation_id")
            if installation_id:
                return self._token_manager.get_token(installation_id) or self._stored_token
            return self._stored_token
        return self._stored_token

    def _build_base_url(self) -> str:
        if self._auth_mode in ("forge", "oauth"):
            api_base_url = self._provider.get("api_base_url", "")
            if api_base_url and "/ex/confluence/" in api_base_url:
                return f"{api_base_url.rstrip('/')}/wiki/rest/api"
            # api_base_url may be in Jira format — extract cloud_id and build Confluence URL
            cloud_id = self._provider.get("cloud_id", "") or _extract_cloud_id(api_base_url)
            return _CLOUD_API_BASE.format(cloud_id=cloud_id)
        instance_url = self._provider.get("instance_url", "").rstrip("/")
        return _DC_API_BASE.format(instance_url=instance_url)

    def _build_v2_base_url(self) -> str:
        if self._auth_mode in ("forge", "oauth"):
            api_base_url = self._provider.get("api_base_url", "")
            if api_base_url and "/ex/confluence/" in api_base_url:
                return f"{api_base_url.rstrip('/')}/wiki/api/v2"
            cloud_id = self._provider.get("cloud_id", "") or _extract_cloud_id(api_base_url)
            return _CLOUD_API_V2_BASE.format(cloud_id=cloud_id)
        instance_url = self._provider.get("instance_url", "").rstrip("/")
        return _DC_API_BASE.format(instance_url=instance_url)

    def _headers(self, token: str) -> dict:
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def list_spaces(self, limit: int = 25) -> List[Dict[str, Any]]:
        """List Confluence spaces accessible to the bot user."""
        token = self._get_token()
        if not token:
            raise ConfluenceClientError("No token available")
        limit = min(limit, 250)
        base = self._build_v2_base_url() if self._auth_mode in ("forge", "oauth") else self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{base}/spaces",
                params={"limit": limit, "type": "global"},
                headers=self._headers(token),
            )
            resp.raise_for_status()
            data = resp.json()
            return data.get("results", [])

    async def search_content(
        self,
        query: str,
        *,
        space_key: Optional[str] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """Full-text search across Confluence pages."""
        token = self._get_token()
        if not token:
            raise ConfluenceClientError("No token available")
        limit = min(limit, 250)
        base = self._build_v2_base_url() if self._auth_mode in ("forge", "oauth") else self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            params: Dict[str, Any] = {"limit": limit, "body-format": "storage"}
            if self._auth_mode in ("forge", "oauth"):
                resp = await client.get(f"{base}/pages", params=params, headers=self._headers(token))
            else:
                cql = f'type=page AND text ~ "{query}"'
                if space_key:
                    cql += f' AND space.key = "{space_key}"'
                resp = await client.get(
                    f"{base}/content/search",
                    params={"cql": cql, "limit": limit, "expand": "space,version"},
                    headers=self._headers(token),
                )
            resp.raise_for_status()
            results = resp.json().get("results", [])
            if query and self._auth_mode in ("forge", "oauth"):
                q = query.lower()
                results = [
                    page
                    for page in results
                    if q in (page.get("title") or "").lower()
                    or q in (page.get("body", {}).get("storage", {}).get("value") or "").lower()
                ]
            if space_key and self._auth_mode in ("forge", "oauth"):
                space_id = await self._space_id_for_key(space_key)
                results = [page for page in results if str(page.get("spaceId") or "") == str(space_id)]
            if self._auth_mode in ("forge", "oauth"):
                results = await self._attach_space_keys(results)
            return results

    async def get_page(self, page_id: str) -> Dict[str, Any]:
        """Retrieve a single page with its body content."""
        token = self._get_token()
        if not token:
            raise ConfluenceClientError("No token available")
        if self._auth_mode in ("forge", "oauth"):
            base = self._build_v2_base_url()
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    f"{base}/pages/{page_id}",
                    params={"body-format": "storage"},
                    headers=self._headers(token),
                )
                resp.raise_for_status()
                page = resp.json()
                return (await self._attach_space_keys([page]))[0]
        base = self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{base}/content/{page_id}",
                params={"expand": "body.storage,version,space,ancestors"},
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()

    async def create_page(
        self,
        space_key: str,
        title: str,
        content: str,
        *,
        parent_id: Optional[str] = None,
        representation: str = "storage",
    ) -> Dict[str, Any]:
        """Create a new Confluence page as the bot user."""
        token = self._get_token()
        if not token:
            raise ConfluenceClientError("No token available")
        if self._auth_mode in ("forge", "oauth"):
            base = self._build_v2_base_url()
            space_id = await self._space_id_for_key(space_key)
            body: Dict[str, Any] = {
                "spaceId": space_id,
                "status": "current",
                "title": title,
                "body": {"representation": representation, "value": content},
            }
            if parent_id:
                body["parentId"] = parent_id
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.post(f"{base}/pages", json=body, headers=self._headers(token))
                resp.raise_for_status()
                return resp.json()

        base = self._build_base_url()

        body: Dict[str, Any] = {
            "type": "page",
            "title": title,
            "space": {"key": space_key},
            "body": {representation: {"value": content, "representation": representation}},
        }
        if parent_id:
            body["ancestors"] = [{"id": parent_id}]

        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{base}/content",
                json=body,
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()

    async def update_page(
        self,
        page_id: str,
        title: str,
        content: str,
        *,
        version: Optional[int] = None,
        representation: str = "storage",
    ) -> Dict[str, Any]:
        """Update a Confluence page's title and content."""
        token = self._get_token()
        if not token:
            raise ConfluenceClientError("No token available")
        # Fetch current version if not provided
        current = await self.get_page(page_id) if version is None or self._auth_mode in ("forge", "oauth") else {}
        if version is None:
            version = current.get("version", {}).get("number", 1)

        if self._auth_mode in ("forge", "oauth"):
            base = self._build_v2_base_url()
            body = {
                "id": page_id,
                "status": current.get("status", "current"),
                "title": title,
                "version": {"number": version + 1},
                "body": {"representation": representation, "value": content},
            }
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.put(f"{base}/pages/{page_id}", json=body, headers=self._headers(token))
                resp.raise_for_status()
                return resp.json()

        base = self._build_base_url()

        body = {
            "id": page_id,
            "type": "page",
            "title": title,
            "version": {"number": version + 1},
            "body": {representation: {"value": content, "representation": representation}},
        }
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.put(
                f"{base}/content/{page_id}",
                json=body,
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()

    async def _space_id_for_key(self, space_key: str) -> str:
        spaces = await self.list_spaces(limit=250)
        for space in spaces:
            if space.get("key") == space_key:
                return str(space.get("id"))
        raise ConfluenceClientError(f"Space not found: {space_key}")

    async def _attach_space_keys(self, pages: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        spaces = await self.list_spaces(limit=250)
        key_by_id = {str(space.get("id")): space.get("key") for space in spaces if space.get("id")}
        for page in pages:
            space_id = str(page.get("spaceId") or "")
            if space_id and key_by_id.get(space_id):
                page["space"] = {"key": key_by_id[space_id], "id": space_id}
        return pages

    async def get_myself(self) -> Dict[str, Any]:
        """Return the current bot user's profile."""
        token = self._get_token()
        if not token:
            raise ConfluenceClientError("No token available")
        base = self._build_base_url()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                f"{base}/user/current",
                headers=self._headers(token),
            )
            resp.raise_for_status()
            return resp.json()


class ConfluenceClientError(Exception):
    """Raised when a Confluence API call cannot be made."""
