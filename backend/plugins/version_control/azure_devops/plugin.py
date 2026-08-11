"""Azure DevOps plugin — version control with auto service-hook setup."""

from __future__ import annotations

import base64
import logging
import os
import re
from typing import Any, Dict, List, Mapping, Optional, Set
from urllib.parse import quote

import httpx

from plugins.base import CredentialPolicy
from plugins.categories import (
    CredentialType,
    PluginCapability,
    PluginCategory,
)
from plugins.version_control.base_vcs import BaseVCSPlugin

logger = logging.getLogger(__name__)

ADO_API_VERSION = "7.1"
PROFILE_URL = "https://app.vssps.visualstudio.com/_apis/profile/profiles/me?api-version=6.0"

SERVICE_HOOK_EVENTS = [
    "git.push",
    "git.pullrequest.created",
    "git.pullrequest.updated",
    "git.pullrequest.merged",
    "build.complete",
    "ms.vss-release.deployment-completed-event",
    "ms.vss-pipelines.run-state-changed-event",
]


def _scope_requires_hooks(scope_str: str) -> bool:
    """Check that OAuth scopes include service-hook write access.

    Returns True when the scope string either:
    - contains ``vso.hooks_write`` (or ``hooks`` for broad matching), or
    - uses the ``.default`` meta-scope (grants all delegated permissions), or
    - uses ``user_impersonation`` (Entra ID delegated — full ADO access).

    An empty scope string returns True (PAT tokens don't carry scope
    metadata — validation happens at runtime via a probe call).
    """
    if not scope_str or not str(scope_str).strip():
        return True
    s = str(scope_str).lower()
    if ".default" in s:
        return True
    if "user_impersonation" in s:
        return True
    return "hooks" in s


def _bearer(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }


def _basic(token: str) -> dict:
    encoded = base64.b64encode(f":{token}".encode()).decode()
    return {
        "Authorization": f"Basic {encoded}",
        "Accept": "application/json",
    }


async def _ado_get(url: str, token: str, **kwargs: Any) -> Any:
    """Authenticated GET with Bearer-first, Basic-fallback."""
    for headers in (_bearer(token), _basic(token)):
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                r = await client.get(url, headers=headers, **kwargs)
            if r.status_code == 200:
                return r.json()
            if r.status_code in (
                401,
                203,
            ) or (300 <= r.status_code < 400):
                continue
            r.raise_for_status()
        except Exception:
            continue
    raise RuntimeError("Azure DevOps authentication failed — token may be expired.")


async def _ado_post(
    url: str,
    token: str,
    json_body: dict,
) -> httpx.Response:
    """Authenticated POST with Bearer-first, Basic-fallback."""
    for headers_fn in (_bearer, _basic):
        hdrs = {
            **headers_fn(token),
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=25, follow_redirects=False) as client:
                r = await client.post(url, headers=hdrs, json=json_body)
            if r.status_code in (200, 201):
                return r
            if r.status_code in (401, 203):
                continue
            return r
        except Exception:
            continue
    raise RuntimeError("Azure DevOps POST failed — auth expired.")


async def _ado_delete(url: str, token: str) -> httpx.Response:
    """Authenticated DELETE with Bearer-first, Basic-fallback."""
    for headers_fn in (_bearer, _basic):
        try:
            async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
                r = await client.delete(url, headers=headers_fn(token))
            if r.status_code in (200, 204):
                return r
            if r.status_code in (401, 203):
                continue
            return r
        except Exception:
            continue
    raise RuntimeError("Azure DevOps DELETE failed — auth expired.")


class AzureDevOpsPlugin(BaseVCSPlugin):
    plugin_id = "azure_devops"
    display_name = "Azure DevOps"
    category = PluginCategory.VERSION_CONTROL
    icon_url = "/static/plugin-icons/azure_devops.svg"
    color = "#0078D7"
    description = "Azure Repos, Pipelines, and Boards integration"
    capabilities: Set[PluginCapability] = {
        PluginCapability.OAUTH,
        PluginCapability.WEBHOOKS,
        PluginCapability.FETCH_REPOS,
        PluginCapability.FETCH_BRANCHES,
        PluginCapability.CLONE_REPO,
        PluginCapability.VERIFY_TOKEN,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.OAUTH,
        supports_refresh=True,
        ttl_seconds=3600,
        refresh_threshold_pct=0.17,
        validate_interval=7200,
    )
    config_schema: Dict[str, Any] = {}

    # ── Plugin OAuth (Entra ID) ───────────────────────

    # Azure DevOps resource ID in Microsoft Entra
    _ADO_RESOURCE = "499b84ac-1321-427f-aa17-267ca6975798"

    # Delegated permissions that MUST be configured on the Entra ID
    # App Registration (Azure Portal → API permissions → Add → Azure DevOps).
    # These are NOT sent as scope values; instead we use `.default` which
    # requests all delegated permissions configured on the app.
    # Documented here for reference:
    REQUIRED_DELEGATED_PERMISSIONS = [
        "vso.code",  # Code (read)
        "vso.build",  # Build (read)
        "vso.hooks_write",  # Service Hooks (read and write)
        "vso.project",  # Project and team (read)
    ]

    # Entra ID scope: `.default` requests all delegated perms configured
    # on the app registration. `offline_access` enables refresh tokens.
    FULL_SCOPES = f"{_ADO_RESOURCE}/.default offline_access"

    def get_authorize_url(
        self,
        client_id: str,
        redirect_uri: str,
        state: str,
    ) -> str:
        """OAuth authorize URL via Microsoft Entra ID.

        Uses the ``{resource}/.default`` scope which requests all
        delegated permissions configured on the App Registration in
        Azure Portal (API permissions → Azure DevOps).
        """
        from urllib.parse import urlencode

        from core.config import get_settings

        settings = get_settings()
        tenant = settings.AZURE_DEVOPS_TENANT_ID
        if not client_id:
            raise ValueError("Azure DevOps OAuth not configured: set AZURE_DEVOPS_CLIENT_ID or ADO_CLIENT_ID.")
        params = {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "response_mode": "query",
            "scope": self.FULL_SCOPES,
            "state": state,
        }
        return f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/authorize?{urlencode(params)}"

    async def exchange_code(
        self,
        code: str,
        redirect_uri: str,
        client_id: str,
        client_secret: str,
    ) -> Dict[str, Any]:
        """Exchange authorization code for access token via Entra ID."""
        from core.config import get_settings

        settings = get_settings()
        tenant = settings.AZURE_DEVOPS_TENANT_ID
        token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
        payload = {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "scope": self.FULL_SCOPES,
        }
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    token_url,
                    data=payload,
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                if resp.status_code != 200:
                    error_text = resp.text
                    logger.error(
                        "Azure token exchange failed: status=%s, body=%s",
                        resp.status_code,
                        error_text[:500],
                    )
                    raise ValueError(f"Token exchange failed: {error_text[:200]}")
                data = resp.json()
                return {
                    "access_token": data.get("access_token"),
                    "refresh_token": data.get("refresh_token"),
                    "expires_in": data.get("expires_in"),
                    "token_type": data.get("token_type", "Bearer"),
                    "scope": data.get("scope", ""),
                }
        except httpx.TimeoutException as e:
            logger.error("Azure token exchange timed out: %s", e)
            raise ValueError("Token exchange timed out — please try again")
        except httpx.HTTPError as e:
            logger.error("Azure token exchange HTTP error: %s", e)
            raise ValueError(f"Token exchange failed: {e}")

    async def get_user_info(self, access_token: str) -> Dict[str, Any]:
        """Get Azure DevOps user profile using Entra-issued token."""
        async with httpx.AsyncClient(timeout=12) as client:
            resp = await client.get(
                PROFILE_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            resp.raise_for_status()
            return resp.json()

    async def get_user_email(self, access_token: str) -> str:
        """Get email from Azure DevOps profile."""
        user_info = await self.get_user_info(access_token)
        email = user_info.get("emailAddress")
        if not email:
            raise ValueError("No email found for Azure DevOps user")
        return email

    # ── VCS interface ─────────────────────────────────

    async def list_repositories(
        self,
        token: str,
        query_params: Mapping[str, str],
    ) -> List[Dict[str, Any]]:
        organization = (query_params.get("organization") or "").strip()
        project = (query_params.get("project") or "").strip()

        if organization and project:
            return await self._list_repos(token, organization, project)

        flattened: List[Dict[str, Any]] = []
        orgs = await self._list_organizations(token)
        for org in orgs[:5]:
            org_name = org.get("name")
            if not org_name:
                continue
            try:
                projects = await self._list_projects(token, org_name)
            except Exception as exc:
                logger.warning(
                    "Failed to list projects for ADO org '%s': %s",
                    org_name,
                    exc,
                )
                continue
            for proj in projects[:20]:
                pname = proj.get("name")
                if not pname:
                    continue
                try:
                    repos = await self._list_repos(token, org_name, pname)
                    flattened.extend(repos)
                except Exception as exc:
                    logger.warning(
                        "Failed to list repos for ADO org='%s' project='%s': %s",
                        org_name,
                        pname,
                        exc,
                    )
                    continue
        return flattened

    async def list_branches(self, token: str, repository: Dict[str, Any]) -> List[Dict[str, Any]]:
        repo_data = repository.get("repo_data") or {}
        organization = (repo_data.get("organization") or repository.get("owner", "")).strip()
        project = (
            repo_data.get("project_name")
            or (repo_data.get("project", {}) if isinstance(repo_data.get("project"), dict) else {}).get("name", "")
        ).strip()
        repo_id = repository.get("external_id") or str(repo_data.get("id", ""))

        if not organization or not project or not repo_id:
            clone_url = repo_data.get("clone_url") or repo_data.get("remote_url") or ""
            m = re.match(
                r"https?://dev\.azure\.com/"
                r"([^/]+)/([^/]+)/_git/",
                clone_url,
            )
            if m:
                organization = organization or m.group(1)
                project = project or m.group(2)

        if not organization or not project or not repo_id:
            raise ValueError("Azure DevOps repository metadata incomplete")

        url = (
            f"https://dev.azure.com/{organization}"
            f"/{project}"
            f"/_apis/git/repositories/{repo_id}/refs"
            f"?filter=heads/"
            f"&api-version={ADO_API_VERSION}"
        )
        data = await _ado_get(url, token)
        refs = data.get("value", []) if isinstance(data, dict) else []
        branches = []
        for ref in refs:
            name = (ref.get("name") or "").replace("refs/heads/", "")
            if name:
                branches.append(
                    {
                        "name": name,
                        "protected": False,
                        "commit": ref.get("objectId"),
                    }
                )
        return sorted(branches, key=lambda x: x["name"])

    def normalize_repo(self, provider_repo: Dict[str, Any]) -> Dict[str, Any]:
        raw_project = provider_repo.get("project")
        organization = provider_repo.get("organization") or provider_repo.get("owner") or ""
        project_name = (
            provider_repo.get("project_name")
            or (raw_project.get("name") if isinstance(raw_project, dict) else raw_project)
            or ""
        )
        repo_data = dict(provider_repo)
        if organization:
            repo_data["organization"] = organization
        if project_name:
            repo_data["project_name"] = project_name
        clone_url = provider_repo.get("remote_url") or provider_repo.get("url")
        if clone_url:
            repo_data["clone_url"] = clone_url

        return {
            "external_id": str(provider_repo.get("id") or ""),
            "owner": (organization or project_name or "azure-devops"),
            "name": provider_repo.get("name") or "",
            "visibility": "private",
            "default_branch": provider_repo.get("default_branch") or "main",
            "repo_data": repo_data,
        }

    def get_clone_url(self, repo: Dict[str, Any]) -> str:
        meta = repo.get("provider_meta") or repo.get("metadata", {})
        url = meta.get("clone_url") or meta.get("remote_url") or repo.get("clone_url")
        if url:
            return str(url)
        organization = meta.get("organization") or repo.get("organization")
        project = meta.get("project") or repo.get("project")
        repo_name = repo.get("name") or (repo.get("full_name", "") or "").split("/")[-1]
        if not organization or not project or not repo_name:
            raise ValueError("Azure DevOps clone requires organization/project/repo metadata")
        return (
            f"https://dev.azure.com/{organization}/{quote(str(project), safe='')}/_git/{quote(str(repo_name), safe='')}"
        )

    def build_git_auth_env(self, token: Optional[str]) -> Dict[str, str]:
        env: Dict[str, str] = {"GIT_TERMINAL_PROMPT": "0"}
        if not token:
            return env
        encoded = base64.b64encode(f":{token}".encode("utf-8")).decode("utf-8")
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {encoded}"
        return env

    # ── Credential lifecycle ──────────────────────────

    async def validate_credential(self, org_id: int, credential: str) -> bool:
        try:
            result = await self.verify_token(credential)
            return result.get("ok", False)
        except Exception:
            return False

    async def verify_token(self, token: str) -> Dict[str, Any]:
        if not token:
            return {"ok": False, "error": "missing"}
        for headers in (
            _bearer(token),
            _basic(token),
        ):
            try:
                async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
                    r = await client.get(PROFILE_URL, headers=headers)
                if r.status_code == 200:
                    data = r.json()
                    return {
                        "ok": True,
                        "display_name": data.get("displayName"),
                        "email": data.get("emailAddress"),
                        "id": data.get("id"),
                    }
            except Exception:
                continue
        return {
            "ok": False,
            "error": "Invalid or expired token",
        }

    # ── Service hook auto-registration ────────────────

    def _get_webhook_url(self, org_id: int) -> str:
        api_public = (
            os.getenv("DEV_WEBHOOK_URL")
            or os.getenv("API_BASE_URL")
            or os.getenv("API_BASE")
            or "http://localhost:8000"
        ).rstrip("/")
        return f"{api_public}/v1/plugins/azure_devops/webhooks?org_id={org_id}"

    def _get_webhook_secret(self, org_id: int) -> str:
        return os.getenv(
            "ADO_WEBHOOK_SECRET",
            f"ct_ado_wh_{org_id}",
        )

    async def _probe_service_hook_access(
        self,
        token: str,
    ) -> Dict[str, Any]:
        """Verify the token can list service-hook subscriptions.

        Calls ``GET /{org}/_apis/hooks/subscriptions`` for the
        first accessible organization. A 200 means the account
        has at least read access to hooks (and almost always
        write as well — ADO doesn't expose separate read/write
        for the hooks REST API). A 401/403 means the token
        lacks the required permissions.
        """
        try:
            orgs = await self._list_organizations(token)
        except Exception as e:
            return {
                "ok": False,
                "reason": (f"Could not list Azure DevOps organizations: {e}"),
            }
        if not orgs:
            return {
                "ok": False,
                "reason": ("No Azure DevOps organizations found for this account."),
            }

        for org_info in orgs[:3]:
            org_name = org_info.get("name")
            if not org_name:
                continue
            url = f"https://dev.azure.com/{org_name}/_apis/hooks/subscriptions?api-version={ADO_API_VERSION}&$top=1"
            try:
                for headers_fn in (_bearer, _basic):
                    async with httpx.AsyncClient(
                        timeout=15,
                        follow_redirects=False,
                    ) as client:
                        r = await client.get(
                            url,
                            headers=headers_fn(token),
                        )
                    if r.status_code == 200:
                        return {
                            "ok": True,
                            "org": org_name,
                        }
                    if r.status_code in (401, 403):
                        return {
                            "ok": False,
                            "reason": (f"HTTP {r.status_code} from {org_name} hooks API — insufficient permissions."),
                        }
                    if r.status_code == 203:
                        continue
            except Exception as e:
                logger.debug(
                    "Hook probe for %s failed: %s",
                    org_name,
                    e,
                )
                continue

        return {
            "ok": False,
            "reason": ("Could not verify service-hook access on any Azure DevOps organization."),
        }

    async def _register_service_hooks(
        self,
        org_id: int,
        token: str,
    ) -> Dict[str, Any]:
        """Create ADO service hooks for all orgs/projects.

        Registers web-hook consumers for push, PR, and
        build events so the platform receives complete
        VCS monitoring data.
        """
        hook_url = self._get_webhook_url(org_id)
        wh_secret = self._get_webhook_secret(org_id)
        registered: List[Dict] = []
        failed: List[Dict] = []

        try:
            orgs = await self._list_organizations(token)
        except Exception as e:
            logger.warning(
                "ADO: could not list orgs for service hooks org_id=%s: %s",
                org_id,
                e,
            )
            return {
                "registered": [],
                "failed": [],
                "error": str(e),
            }

        for org_info in orgs[:5]:
            org_name = org_info.get("name")
            if not org_name:
                continue
            try:
                projects = await self._list_projects(token, org_name)
            except Exception:
                continue

            for proj in projects[:20]:
                proj_id = proj.get("id", "")
                proj_name = proj.get("name", "")
                if not proj_id:
                    continue

                for event_type in SERVICE_HOOK_EVENTS:
                    payload = {
                        "publisherId": (self._publisher_for_event(event_type)),
                        "eventType": event_type,
                        "publisherInputs": {
                            "projectId": proj_id,
                        },
                        "consumerId": "webHooks",
                        "consumerActionId": ("httpRequest"),
                        "consumerInputs": {
                            "url": hook_url,
                            "httpHeaders": (f"X-CT-Org-Id: {org_id}"),
                            "basicAuthUsername": "",
                            "basicAuthPassword": (wh_secret),
                        },
                    }
                    sub_url = (
                        f"https://dev.azure.com/{org_name}/_apis/hooks/subscriptions?api-version={ADO_API_VERSION}"
                    )
                    try:
                        r = await _ado_post(sub_url, token, payload)
                        if r.status_code in (200, 201):
                            sub_data = r.json()
                            registered.append(
                                {
                                    "org": org_name,
                                    "project": proj_name,
                                    "event": event_type,
                                    "sub_id": sub_data.get("id"),
                                }
                            )
                            logger.info(
                                "ADO service hook: %s/%s event=%s org_id=%s",
                                org_name,
                                proj_name,
                                event_type,
                                org_id,
                            )
                        elif r.status_code == 409:
                            registered.append(
                                {
                                    "org": org_name,
                                    "project": proj_name,
                                    "event": event_type,
                                    "note": ("already_exists"),
                                }
                            )
                        else:
                            failed.append(
                                {
                                    "org": org_name,
                                    "project": proj_name,
                                    "event": event_type,
                                    "status": (r.status_code),
                                    "error": r.text[:200],
                                }
                            )
                    except Exception as e:
                        failed.append(
                            {
                                "org": org_name,
                                "project": proj_name,
                                "event": event_type,
                                "error": str(e),
                            }
                        )

        return {
            "registered": registered,
            "failed": failed,
        }

    def _publisher_for_event(self, event_type: str) -> str:
        """Map event type to ADO publisher ID."""
        if event_type.startswith("git."):
            return "tfs"
        if event_type.startswith("build."):
            return "tfs"
        if "release" in event_type:
            return "rm"
        if "pipelines" in event_type:
            return "pipelines"
        return "tfs"

    async def _cleanup_service_hooks(self, org_id: int, token: str) -> int:
        """Remove our service hooks on disconnect."""
        hook_url = self._get_webhook_url(org_id)
        removed = 0

        try:
            orgs = await self._list_organizations(token)
        except Exception:
            return 0

        for org_info in orgs[:5]:
            org_name = org_info.get("name")
            if not org_name:
                continue
            list_url = f"https://dev.azure.com/{org_name}/_apis/hooks/subscriptions?api-version={ADO_API_VERSION}"
            try:
                data = await _ado_get(list_url, token)
            except Exception:
                continue

            for sub in data.get("value", []):
                consumer_inputs = sub.get("consumerInputs") or {}
                if consumer_inputs.get("url") == hook_url:
                    sub_id = sub.get("id")
                    del_url = (
                        f"https://dev.azure.com"
                        f"/{org_name}/_apis/hooks"
                        f"/subscriptions/{sub_id}"
                        f"?api-version="
                        f"{ADO_API_VERSION}"
                    )
                    try:
                        await _ado_delete(del_url, token)
                        removed += 1
                    except Exception:
                        continue

        return removed

    # ── Plugin lifecycle ──────────────────────────────

    async def connect(
        self,
        org_id: int,
        config: dict,
        *,
        user: dict | None = None,
    ) -> dict:
        from core.config import get_settings

        if get_settings().is_on_prem:
            return await self._connect_on_prem(org_id, config, user=user)

        token = config.get("access_token") or config.get("token", "")
        if not token:
            return {
                "status": "error",
                "error": "access_token is required",
            }

        who = await self.verify_token(token)
        if not who.get("ok"):
            return {
                "status": "error",
                "error": who.get("error", "Invalid token"),
            }

        scope_str = config.get("scope") or config.get("token_scope") or ""
        scope_str = str(scope_str).strip()

        # ── Gate 1: OAuth scope must include hooks ────
        if not _scope_requires_hooks(scope_str):
            return {
                "status": "error",
                "error": (
                    "Azure DevOps OAuth scopes do not include "
                    "service-hook write access (vso.hooks_write). "
                    "CognitivTrust requires org-level webhook "
                    "creation and event subscriptions. "
                    "Please reconnect using an account that "
                    "can approve the full integration scopes."
                ),
                "scopes_granted": scope_str,
            }

        # ── Gate 2: runtime probe — can we list hooks? ─
        probe = await self._probe_service_hook_access(token)
        if not probe.get("ok"):
            detail = probe.get("reason", "unknown")
            return {
                "status": "error",
                "error": (
                    "Azure DevOps rejected the service-hook "
                    "permission check. This account does not "
                    "have admin-level access to configure "
                    "webhook creation and event subscriptions "
                    "at the organization level. "
                    f"Detail: {detail}. "
                    "To connect, use an account that is a "
                    "Project Collection Administrator or has "
                    "the 'Edit subscriptions' service-hook "
                    "permission in Azure DevOps."
                ),
            }

        # ── Gate 3: attempt to register the hooks ──────
        # Hook registration requires a publicly-reachable URL.
        # In local dev (localhost) this will always fail, so we
        # treat failures as warnings — the connection itself is
        # valid and the user can set up hooks later or via ngrok.
        wh_result = await self._register_service_hooks(org_id, token)
        hooks_warning = None
        if wh_result.get("error"):
            hooks_warning = (
                "Service hook auto-registration failed: "
                f"{wh_result.get('error')}. "
                "You can register webhooks manually in "
                "Azure DevOps Project Settings → Service Hooks."
            )
            logger.warning(
                "ADO service hook registration error for org_id=%s: %s",
                org_id,
                wh_result.get("error"),
            )
        elif not wh_result.get("registered") and wh_result.get("failed"):
            sample = wh_result["failed"][:2]
            sample_msgs = "; ".join(f.get("error", "unknown")[:80] for f in sample)
            hooks_warning = (
                "Could not register any service hooks "
                f"({len(wh_result['failed'])} failed). "
                f"Detail: {sample_msgs}. "
                "Webhooks can be configured manually or "
                "by re-connecting with a public callback URL."
            )
            logger.warning(
                "ADO: all %d service hook registrations failed for org_id=%s. Sample: %s",
                len(wh_result["failed"]),
                org_id,
                sample_msgs,
            )

        token_scope_persist = scope_str or ("user_impersonation")

        provider_data = {
            **who,
            "azure_integration_mode": "full",
            "webhook_secret": self._get_webhook_secret(org_id),
            "service_hooks": wh_result,
        }

        db_result = self.persist_connection(
            org_id,
            access_token=token,
            token_scope=token_scope_persist,
            integration_identifier=who.get("display_name", ""),
            config={k: v for k, v in config.items() if k not in ("access_token", "token")},
            provider_data=provider_data,
            connected_by=user["id"] if user else None,
        )

        result = {
            "status": "connected",
            "plugin_id": self.plugin_id,
            "hooks_registered": len(wh_result.get("registered", [])),
            "hooks_failed": len(wh_result.get("failed", [])),
            **db_result,
        }
        if hooks_warning:
            result["warning"] = hooks_warning
        return result

    async def _connect_on_prem(
        self,
        org_id: int,
        config: dict,
        *,
        user: dict | None = None,
    ) -> dict:
        """Connect Azure DevOps using a Personal Access Token (on-prem mode).

        Accepts ``{"pat": "...", "organization": "..."}`` from the on-prem form.
        Validates the PAT via the profile endpoint, then persists the connection.
        Service hook auto-registration is attempted best-effort — failures become
        warnings rather than errors so the connection still succeeds.
        """
        pat = (config.get("pat") or "").strip()
        if not pat:
            return {
                "status": "error",
                "error": "pat is required for on-prem Azure DevOps connection",
            }

        organization = (config.get("organization") or "").strip()
        if not organization:
            return {
                "status": "error",
                "error": "organization is required for on-prem Azure DevOps connection",
            }

        # Best-effort PAT verification — VSSPS may be unreachable from Docker
        who = await self.verify_token(pat)
        verify_warning = None
        if not who.get("ok"):
            logger.warning(
                "ADO on-prem: PAT verification probe failed for org_id=%s: %s",
                org_id,
                who.get("error"),
            )
            verify_warning = (
                "PAT verification via VSSPS profile endpoint failed — "
                "the backend may not have internet access to app.vssps.visualstudio.com. "
                "The PAT has been stored; health_check will re-validate when connectivity is available."
            )
            who = {"ok": True, "display_name": "", "email": "", "id": ""}

        # Best-effort service hook registration; PATs with hooks_write scope
        # will register automatically, others can configure manually.
        wh_result = await self._register_service_hooks(org_id, pat)
        hooks_warning = None
        if wh_result.get("error") or (not wh_result.get("registered") and wh_result.get("failed")):
            hooks_warning = (
                "Service hook auto-registration skipped or failed. "
                "Register webhooks manually in Azure DevOps Project Settings → Service Hooks. "
                f"Webhook URL: {self._get_webhook_url(org_id)}"
            )
            logger.warning(
                "ADO on-prem: hook registration not completed for org_id=%s",
                org_id,
            )

        webhook_secret = self._get_webhook_secret(org_id)

        db_result = self.persist_connection(
            org_id,
            access_token=pat,
            token_scope="pat",
            integration_identifier=who.get("display_name") or who.get("email", ""),
            config={"organization": organization},
            provider_data={
                **who,
                "azure_integration_mode": "on_prem",
                "organization": organization,
                "webhook_secret": webhook_secret,
                "service_hooks": wh_result,
            },
            connected_by=user["id"] if user else None,
        )

        result: dict = {
            "status": "connected",
            "plugin_id": self.plugin_id,
            "deployment_mode": "on_prem",
            "hooks_registered": len(wh_result.get("registered", [])),
            "hooks_failed": len(wh_result.get("failed", [])),
            **db_result,
        }
        warnings = [w for w in [verify_warning, hooks_warning] if w]
        if warnings:
            result["warning"] = " | ".join(warnings)
        return result

    async def list_pull_requests(
        self,
        token: str,
        owner: str,
        repo: str,
        *,
        base: Optional[str] = None,
        state: str = "open",
    ) -> List[Dict[str, Any]]:
        """List pull requests via the Azure DevOps Git REST API.

        *owner*  — ADO organisation name (e.g. ``"contoso"``)
        *repo*   — full ``org/project/_git/repo`` path **or** just the
                   repository name when *owner* contains the org and the
                   caller stored the ADO project name in the repo record.

        The ``repo`` field accepted here mirrors what is stored in
        ``OrgRepository.full_name``.  For ADO repos that looks like
        ``"<org>/<project>/_git/<repo-name>"``.  We parse the parts out so
        callers don't need to know the ADO-specific URL structure.
        """
        # Parse "org/project/_git/repoName" or fall back to owner + repo.
        parts = repo.split("/")
        if len(parts) >= 4 and parts[2] == "_git":
            ado_org = parts[0]
            ado_project = parts[1]
            ado_repo = parts[3]
        elif len(parts) == 2:
            ado_org = owner
            ado_project = parts[0]
            ado_repo = parts[1]
        else:
            ado_org = owner
            ado_project = owner
            ado_repo = repo

        pr_state = "active" if state == "open" else state
        url = (
            f"https://dev.azure.com/{ado_org}/{ado_project}"
            f"/_apis/git/repositories/{ado_repo}/pullrequests"
            f"?searchCriteria.status={pr_state}&api-version=7.1"
        )
        if base:
            url += f"&searchCriteria.targetRefName=refs/heads/{base}"

        try:
            data = await _ado_get(url, token)
        except Exception as exc:
            logger.warning(
                "ADO list_pull_requests failed for %s/%s: %s",
                ado_org,
                ado_repo,
                exc,
            )
            return []

        prs = data.get("value") or []
        results: List[Dict[str, Any]] = []
        repo_full_name = f"{ado_org}/{ado_project}/_git/{ado_repo}"

        for pr in prs:
            created_by = pr.get("createdBy") or {}
            source_ref = pr.get("sourceRefName", "").removeprefix("refs/heads/")
            target_ref = pr.get("targetRefName", "").removeprefix("refs/heads/")
            last_merge = pr.get("lastMergeSourceCommit") or {}
            results.append(
                {
                    "number": pr.get("pullRequestId"),
                    "title": pr.get("title", ""),
                    "state": pr.get("status", "active"),
                    "author": (created_by.get("uniqueName") or created_by.get("displayName") or ""),
                    "html_url": (
                        f"https://dev.azure.com/{ado_org}"
                        f"/{ado_project}/_git/{ado_repo}"
                        f"/pullrequest/{pr.get('pullRequestId')}"
                    ),
                    "head_sha": last_merge.get("commitId", ""),
                    "base_branch": target_ref,
                    "head_ref": source_ref,
                    "draft": pr.get("isDraft", False),
                    "created_at": pr.get("creationDate"),
                    "updated_at": pr.get("closedDate") or pr.get("creationDate"),
                    "repo_full_name": repo_full_name,
                }
            )
        return results

    async def disconnect(self, org_id: int) -> None:
        token = self.get_stored_token(org_id)
        if token:
            try:
                removed = await self._cleanup_service_hooks(org_id, token)
                logger.info(
                    "Cleaned up %d ADO service hooks for org_id=%s",
                    removed,
                    org_id,
                )
            except Exception as e:
                logger.warning(
                    "ADO service hook cleanup failed org_id=%s: %s",
                    org_id,
                    e,
                )
        self.persist_disconnection(org_id)

    async def health_check(self, org_id: int) -> dict:
        from core.config import get_settings

        token = self.get_stored_token(org_id)
        if not token:
            return {
                "healthy": False,
                "plugin_id": self.plugin_id,
                "error": "no_token",
            }
        who = await self.verify_token(token)
        if not who.get("ok") and get_settings().is_on_prem:
            # Best-effort: VSSPS may not be reachable from the Docker container.
            # Return healthy with a warning rather than a hard failure so the
            # on-prem integration is not considered broken.
            logger.warning(
                "ADO on-prem: health_check VSSPS probe failed for org_id=%s: %s — returning best-effort healthy.",
                org_id,
                who.get("error"),
            )
            return {
                "healthy": True,
                "plugin_id": self.plugin_id,
                "display_name": None,
                "warning": (
                    "PAT verification via VSSPS is unavailable from the backend container. "
                    "Token is stored; connectivity-dependent operations may still work."
                ),
            }
        return {
            "healthy": who.get("ok", False),
            "plugin_id": self.plugin_id,
            "display_name": who.get("display_name"),
            "error": who.get("error"),
        }

    # ── Webhook event handling ────────────────────────

    async def handle_webhook(
        self,
        org_id: int,
        payload: dict,
        headers: dict,
    ) -> dict:
        """Process inbound Azure DevOps service hook events.

        Extracts structured metadata from push, PR,
        build, release, and pipeline events.
        """
        event_type = payload.get("eventType", "unknown")
        resource = payload.get("resource") or {}
        msg = (payload.get("message") or {}).get("text", "")
        result = {
            "status": "processed",
            "event_type": f"ado.{event_type}",
            "subscription_id": payload.get("subscriptionId", ""),
            "message": msg[:500] if msg else "",
        }

        if event_type == "git.push":
            repo = resource.get("repository") or {}
            result["repository"] = repo.get("name", "")
            result["project"] = (repo.get("project") or {}).get("name", "")
            commits = resource.get("commits") or []
            result["commit_count"] = len(commits)
            pushby = resource.get("pushedBy") or {}
            result["pushed_by"] = pushby.get("displayName", "")
            ref_updates = resource.get("refUpdates") or []
            if ref_updates:
                result["ref"] = ref_updates[0].get("name", "")
                result["old_oid"] = ref_updates[0].get("oldObjectId", "")
                result["new_oid"] = ref_updates[0].get("newObjectId", "")

        elif event_type.startswith("git.pullrequest"):
            result["pr_id"] = resource.get("pullRequestId")
            result["pr_title"] = resource.get("title", "")
            result["pr_status"] = resource.get("status", "")
            result["source_branch"] = resource.get("sourceRefName", "").replace("refs/heads/", "")
            result["target_branch"] = resource.get("targetRefName", "").replace("refs/heads/", "")
            created_by = resource.get("createdBy") or {}
            result["author"] = created_by.get("displayName", "")
            result["merge_status"] = resource.get("mergeStatus", "")
            repo = resource.get("repository") or {}
            result["repository"] = repo.get("name", "")

        elif event_type == "build.complete":
            result["build_number"] = resource.get("buildNumber", "")
            result["build_status"] = resource.get("status", "")
            result["build_result"] = resource.get("result", "")
            definition = resource.get("definition") or {}
            result["pipeline_name"] = definition.get("name", "")
            result["source_branch"] = resource.get("sourceBranch", "").replace("refs/heads/", "")
            requested_for = resource.get("requestedFor") or {}
            result["requested_by"] = requested_for.get("displayName", "")

        elif "release" in event_type:
            env_data = resource.get("environment") or {}
            result["release_name"] = (resource.get("release") or {}).get("name", "")
            result["environment"] = env_data.get("name", "")
            result["deploy_status"] = env_data.get("status", "")

        elif "pipelines" in event_type:
            pipeline = resource.get("pipeline") or {}
            result["pipeline_name"] = pipeline.get("name", "")
            run = resource.get("run") or resource
            result["run_state"] = run.get("state", "")
            result["run_result"] = run.get("result", "")

        # ── Brain bridge (additive; BRAIN_ENABLED-gated) ──
        try:
            from services.brain_bridge import (
                fork_emit_raw_ado as _brain_emit_raw_ado,
            )
            from services.brain_bridge import (
                prewarm_pr as _brain_prewarm_pr,
            )

            _brain_emit_raw_ado(
                {
                    "kind": result.get("event_type"),
                    "eventType": event_type,
                    "org_id": org_id or 0,
                    "repo": result.get("repository"),
                    "branch": result.get("source_branch"),
                    "ref": result.get("ref"),
                    "actor": result.get("author") or result.get("pushed_by"),
                    "resource": resource,
                    "raw": payload,
                }
            )
            if event_type == "git.pullrequest.created" and result.get("pr_id"):
                _brain_prewarm_pr(org_id=org_id or 0, pr_id=str(result["pr_id"]))
        except Exception:
            logger.debug("brain_bridge ado fork-emit failed", exc_info=True)

        return result

    # ── Internal helpers ──────────────────────────────

    async def _list_organizations(self, token: str) -> List[Dict[str, Any]]:
        who = await self.verify_token(token)
        if not who.get("ok"):
            logger.warning(
                "ADO: token verification via VSSPS failed (%s) — "
                "cannot enumerate organizations; returning empty list. "
                "Pass explicit 'organization' and 'project' query params to list repos.",
                who.get("error", "unknown"),
            )
            return []
        member_id = who.get("id")
        if not member_id:
            return []
        url = f"https://app.vssps.visualstudio.com/_apis/accounts?memberId={member_id}&api-version=6.0"
        data = await _ado_get(url, token)
        return [
            {
                "id": o.get("accountId"),
                "name": o.get("accountName"),
            }
            for o in data.get("value", [])
        ]

    async def _list_projects(self, token: str, organization: str) -> List[Dict[str, Any]]:
        url = f"https://dev.azure.com/{organization}/_apis/projects?api-version={ADO_API_VERSION}"
        data = await _ado_get(url, token)
        return [
            {
                "id": p.get("id"),
                "name": p.get("name"),
            }
            for p in data.get("value", [])
        ]

    async def _list_repos(
        self,
        token: str,
        organization: str,
        project: str,
    ) -> List[Dict[str, Any]]:
        url = f"https://dev.azure.com/{organization}/{project}/_apis/git/repositories?api-version={ADO_API_VERSION}"
        data = await _ado_get(url, token)
        repos = []
        for r in data.get("value", []):
            default_branch = (r.get("defaultBranch") or "").replace("refs/heads/", "")
            proj = r.get("project") or {}
            repos.append(
                {
                    "id": r.get("id"),
                    "name": r.get("name"),
                    "default_branch": default_branch,
                    "remote_url": r.get("remoteUrl"),
                    "organization": organization,
                    "project_name": project,
                    "project": {
                        "id": proj.get("id"),
                        "name": proj.get("name"),
                    },
                }
            )
        return repos

    # ── Phase 2: Metrics Engine operations ──────────────────────────────────

    async def get_pr_reviews(
        self,
        token: str,
        owner: str,
        repo: str,
        pr_number: int,
    ) -> List[Dict[str, Any]]:
        """Fetch PR review threads from Azure DevOps.

        Uses the PR threads API. Each thread with a ``status`` is treated
        as a review event; individual comments within are counted.
        ``owner`` is the ADO organisation, ``repo`` is ``project/repoName``.
        """
        parts = repo.split("/", 1)
        if len(parts) != 2:
            logger.warning("get_pr_reviews: repo=%r does not contain project/repo", repo)
            return []
        project, repo_name = parts

        url = (
            f"https://dev.azure.com/{owner}/{project}"
            f"/_apis/git/repositories/{repo_name}"
            f"/pullRequests/{pr_number}/threads?api-version=7.1"
        )
        reviews: List[Dict[str, Any]] = []
        try:
            data = await _ado_get(url, token)
            for thread in data.get("value", []):
                status = (thread.get("status") or "").lower()
                if not status or status == "unknown":
                    continue
                state_map = {
                    "active": "commented",
                    "fixed": "approved",
                    "wontfix": "dismissed",
                    "closed": "approved",
                    "bydesign": "dismissed",
                    "pending": "commented",
                }
                identity = thread.get("identities") or {}
                reviewer = "unknown"
                for _k, v in identity.items():
                    reviewer = v.get("displayName") or v.get("uniqueName") or "unknown"
                    break
                comments = thread.get("comments") or []
                published = thread.get("publishedDate") or ""
                reviews.append(
                    {
                        "reviewer": reviewer,
                        "state": state_map.get(status, "commented"),
                        "submitted_at": published,
                        "body": comments[0].get("content") if comments else None,
                        "comments_count": len(comments),
                    }
                )
        except Exception as exc:
            logger.warning(
                "get_pr_reviews: %s/%s #%s error: %s",
                owner,
                repo,
                pr_number,
                exc,
            )
        return reviews

    async def get_deployment_events(
        self,
        token: str,
        owner: str,
        repo: str,
        ref: str,
    ) -> List[Dict[str, Any]]:
        """Fetch deployments from Azure Pipelines runs API.

        ``owner`` = ADO org, ``repo`` = ``project/repoName``.
        Queries pipeline runs filtered by the commit/branch ref.
        """
        parts = repo.split("/", 1)
        if len(parts) != 2:
            return []
        project, _repo_name = parts

        url = (
            f"https://dev.azure.com/{owner}/{project}"
            f"/_apis/build/builds?branchName=refs/heads/{ref}"
            f"&queryOrder=finishTimeDescending&$top=20&api-version=7.1"
        )
        deployments: List[Dict[str, Any]] = []
        try:
            data = await _ado_get(url, token)
            state_map = {
                "succeeded": "success",
                "partiallySucceeded": "success",
                "failed": "failure",
                "canceled": "error",
                "inProgress": "in_progress",
                "notStarted": "pending",
            }
            for build in data.get("value", []):
                result = (build.get("result") or build.get("status") or "").lower()
                deployments.append(
                    {
                        "environment": build.get("definition", {}).get("name", "unknown"),
                        "state": state_map.get(result, result),
                        "created_at": build.get("queueTime", ""),
                        "updated_at": build.get("finishTime") or build.get("startTime", ""),
                        "creator": (build.get("requestedBy") or {}).get("displayName"),
                        "description": build.get("buildNumber"),
                    }
                )
        except Exception as exc:
            logger.warning(
                "get_deployment_events: %s/%s ref=%s error: %s",
                owner,
                repo,
                ref,
                exc,
            )
        return deployments

    async def get_file_blame(
        self,
        token: str,
        owner: str,
        repo: str,
        path: str,
        ref: str = "HEAD",
    ) -> Dict[str, Any]:
        """Approximate blame via Azure DevOps commits-for-item API.

        ADO has no dedicated blame endpoint. We fetch commits that touched
        the file and build a simplified blame structure. This is lower
        fidelity than GitHub's GraphQL blame but sufficient for survival
        analysis at the file level.
        """
        parts = repo.split("/", 1)
        result: Dict[str, Any] = {"file_path": path, "ref": ref, "ranges": []}
        if len(parts) != 2:
            return result
        project, repo_name = parts

        url = (
            f"https://dev.azure.com/{owner}/{project}"
            f"/_apis/git/repositories/{repo_name}"
            f"/commits?searchCriteria.itemPath={path}"
            f"&searchCriteria.itemVersion.version={ref}"
            f"&$top=50&api-version=7.1"
        )
        try:
            data = await _ado_get(url, token)
            for commit in data.get("value", []):
                result["ranges"].append(
                    {
                        "start_line": 1,
                        "end_line": 1,
                        "commit_sha": commit.get("commitId", ""),
                        "author": (commit.get("author") or {}).get("name", ""),
                        "date": (commit.get("author") or {}).get("date", ""),
                    }
                )
        except Exception as exc:
            logger.warning(
                "get_file_blame: %s/%s %s@%s error: %s",
                owner,
                repo,
                path,
                ref,
                exc,
            )
        return result

    async def handle_security_alert(
        self,
        webhook_payload: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Normalise Azure Advanced Security alert webhooks.

        Azure Advanced Security sends alerts via service hooks. Returns
        ``None`` if Advanced Security is not enabled or the payload is
        unrecognised.
        """
        resource = webhook_payload.get("resource") or {}
        alert_type_raw = resource.get("alertType", "")
        if not alert_type_raw:
            return None

        type_map = {
            "code": "code_scanning",
            "secret": "secret_scanning",
            "dependency": "dependabot",
        }
        severity_map = {
            "critical": "critical",
            "high": "high",
            "medium": "medium",
            "low": "low",
            "note": "low",
            "warning": "medium",
            "error": "high",
        }
        state_raw = (resource.get("state") or "").lower()
        return {
            "alert_type": type_map.get(alert_type_raw.lower(), "code_scanning"),
            "severity": severity_map.get((resource.get("severity") or "medium").lower(), "medium"),
            "file_path": (resource.get("physicalLocation") or {}).get("filePath"),
            "rule_id": resource.get("ruleId") or resource.get("toolName", "unknown"),
            "description": resource.get("title") or resource.get("message", ""),
            "created_at": resource.get("firstSeenDate", ""),
            "state": "open" if state_raw in ("active", "new") else "fixed" if state_raw == "fixed" else "dismissed",
        }

    # ------------------------------------------------------------------
    # Zero-clone content API
    # ------------------------------------------------------------------

    async def resolve_ref_sha(
        self,
        token: str,
        owner: str,
        repo: str,
        ref: str,
    ) -> str:
        """Resolve a branch name to its commit SHA.

        For ADO *owner* is the ADO organisation, *repo* is ``"project/repo_name"``.
        Returns *ref* unchanged if already a SHA or on failure.
        """
        if len(ref) == 40 and all(c in "0123456789abcdefABCDEF" for c in ref):
            return ref
        parts = repo.split("/", 1)
        if len(parts) != 2:
            return ref
        project, repo_name = parts
        url = (
            f"https://dev.azure.com/{owner}/{project}"
            f"/_apis/git/repositories/{repo_name}"
            f"/refs?filter=heads/{ref}&api-version={ADO_API_VERSION}"
        )
        try:
            data = await _ado_get(url, token)
            for item in data.get("value", []):
                if item.get("name", "").endswith(f"/{ref}"):
                    return item.get("objectId", ref)
        except Exception as exc:
            logger.warning("resolve_ref_sha: %s/%s@%s error: %s", owner, repo, ref, exc)
        return ref

    async def get_repository_tree(
        self,
        token: str,
        owner: str,
        repo: str,
        ref: str = "HEAD",
        recursive: bool = True,
    ) -> List[Dict[str, Any]]:
        """Fetch the full item list using the Azure DevOps Items API.

        ADO *repo* format: ``"project/repo_name"``.

        Returns:
            List of ``{"path": ..., "type": ..., "sha": ..., "size": ...}`` dicts.
        """
        parts = repo.split("/", 1)
        if len(parts) != 2:
            return []
        project, repo_name = parts
        url = (
            f"https://dev.azure.com/{owner}/{project}"
            f"/_apis/git/repositories/{repo_name}"
            f"/items?recursionLevel={'Full' if recursive else 'OneLevel'}"
            f"&versionDescriptor.version={ref}"
            f"&api-version={ADO_API_VERSION}"
        )
        try:
            data = await _ado_get(url, token)
            entries = []
            for item in data.get("value", []):
                git_item_type = item.get("gitObjectType", "blob").lower()
                entry_type = "blob" if git_item_type in ("blob", "file") else "tree"
                raw_path = item.get("path", "").lstrip("/")
                entries.append(
                    {
                        "path": raw_path,
                        "type": entry_type,
                        "sha": item.get("objectId", ""),
                        "size": item.get("contentMetadata", {}).get("contentLength", 0) or 0,
                    }
                )
            return entries
        except Exception as exc:
            logger.warning("get_repository_tree: %s/%s error: %s", owner, repo, exc)
            return []

    async def get_file_content(
        self,
        token: str,
        owner: str,
        repo: str,
        path: str,
        ref: str = "HEAD",
    ) -> Dict[str, Any]:
        """Fetch a single file's text content from Azure DevOps.

        ADO *repo* format: ``"project/repo_name"``.

        Raises:
            FileNotFoundError: On HTTP 404.
            RuntimeError: On other non-200 responses.
        """
        parts = repo.split("/", 1)
        if len(parts) != 2:
            raise RuntimeError(f"Invalid ADO repo format (expected project/repo): {repo!r}")
        project, repo_name = parts
        encoded_path = quote(path, safe="")
        url = (
            f"https://dev.azure.com/{owner}/{project}"
            f"/_apis/git/repositories/{repo_name}"
            f"/items?path={encoded_path}"
            f"&versionDescriptor.version={ref}"
            f"&api-version={ADO_API_VERSION}"
        )
        for hdrs in (_bearer(token), _basic(token)):
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    r = await client.get(url, headers=hdrs)
                if r.status_code == 404:
                    raise FileNotFoundError(f"File not found: {owner}/{repo}/{path}@{ref}")
                if r.status_code == 200:
                    content = r.text
                    return {
                        "path": path,
                        "content": content,
                        "encoding": "utf-8",
                        "sha": "",
                        "size": len(content.encode()),
                    }
                if r.status_code in (401, 203):
                    continue
                raise RuntimeError(f"get_file_content: {owner}/{repo}/{path} HTTP {r.status_code}")
            except FileNotFoundError:
                raise
            except RuntimeError:
                raise
            except Exception:
                continue
        raise RuntimeError("Azure DevOps authentication failed for get_file_content")

    async def get_files_batch(
        self,
        token: str,
        owner: str,
        repo: str,
        paths: List[str],
        ref: str = "HEAD",
    ) -> List[Dict[str, Any]]:
        """Fetch multiple files concurrently with a semaphore of 5.

        Files that fail are silently skipped.
        """
        import asyncio as _asyncio

        sem = _asyncio.Semaphore(5)

        async def _fetch(path: str):
            async with sem:
                try:
                    return await self.get_file_content(token, owner, repo, path, ref=ref)
                except FileNotFoundError:
                    return None
                except Exception as exc:
                    logger.warning("get_files_batch ADO: %s/%s/%s error: %s", owner, repo, path, exc)
                    return None

        results = await _asyncio.gather(*[_fetch(p) for p in paths])
        return [r for r in results if r is not None]


plugin = AzureDevOpsPlugin()
