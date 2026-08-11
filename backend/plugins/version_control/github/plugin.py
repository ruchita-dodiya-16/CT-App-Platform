"""GitHub plugin — GitHub App-based VCS integration.

Authentication Model
~~~~~~~~~~~~~~~~~~~~
This plugin uses the GitHub App installation model, NOT OAuth.

* **Platform login** (identifying users) uses a separate OAuth App
  (`GH_CLIENT_ID` / `GH_CLIENT_SECRET`) with identity-only scopes
  (``read:user user:email``). That lives in ``services/oauth_providers.py``
  and is untouched by this plugin.

* **Org integration** (repo access, PR analysis, webhooks) uses the
  GitHub App installation model:
  1. User installs the GitHub App on their GitHub org.
  2. GitHub sends an ``installation.created`` webhook.
  3. Platform stores the ``installation_id`` in ``plugin_configs.provider_data``.
  4. Every API call generates a short-lived installation token via JWT exchange.

Multi-GitHub-Org Support
~~~~~~~~~~~~~~~~~~~~~~~~
A single platform org can have multiple GitHub orgs connected via separate
App installations.  All installations are stored in a single
``plugin_configs`` row as ``provider_data.installations[]``.

Token Lifecycle
~~~~~~~~~~~~~~~
Managed internally by :class:`GitHubAppTokenManager` in ``token_manager.py``:
- App JWT (RS256, 8-min TTL)
- Installation access token (1-hr TTL, cached in Redis per installation_id)
- Distributed lock prevents concurrent refresh
"""

from __future__ import annotations

import base64
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Set
from urllib.parse import quote

import httpx

from plugins.base import CredentialPolicy, CredentialResult
from plugins.categories import (
    CredentialType,
    PluginCapability,
    PluginCategory,
)
from plugins.version_control.base_vcs import BaseVCSPlugin

logger = logging.getLogger(__name__)

API_BASE = "https://api.github.com"
API_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
}

# Redis key for installation_id -> org_id mapping (fast webhook routing)
_INSTALL_MAP_KEY = "github:installation_map:{installation_id}"


def _headers(token: str) -> dict:
    return {
        **API_HEADERS,
        "Authorization": f"Bearer {token}",
    }


def _maybe_reactivate_project(session, project_id: int, org_id: int) -> None:
    """Reactivate a project if it was marked inactive due to all repos being inactive.

    Called when a repo is reactivated during GitHub App re-installation.
    """
    try:
        from database.models.project_models import Project

        project = (
            session.query(Project)
            .filter(
                Project.id == project_id,
                Project.org_id == org_id,
                Project.status == "inactive",
            )
            .first()
        )
        if not project:
            return

        # Reactivate the project — a user explicitly reconnected the GitHub App
        project.status = "active"
        logger.info(
            "Reactivated previously inactive project id=%s org=%s (repos reconnected)",
            project_id,
            org_id,
        )
    except Exception as exc:
        logger.warning(
            "_maybe_reactivate_project: could not reactivate project_id=%s: %s",
            project_id,
            exc,
        )


def _get_token_manager():
    """Lazy-load and return the singleton GitHubAppTokenManager.

    Uses Redis from the application cache and settings from config.
    Returns None if GitHub App is not configured (GH_APP_ID unset).
    """
    from core.config import get_settings
    from plugins.version_control.github.token_manager import (
        GitHubAppTokenError,
        GitHubAppTokenManager,
        decode_private_key,
    )

    settings = get_settings()
    if not settings.GH_APP_ID:
        return None

    try:
        from core.redis_pool import get_redis

        redis_client = get_redis()
    except Exception:
        # Fallback for test environments without Redis
        try:
            import redis as redis_lib

            redis_client = redis_lib.from_url(settings.REDIS_URL)
        except Exception:
            return None

    try:
        private_key = decode_private_key(settings.GH_APP_PRIVATE_KEY)
    except GitHubAppTokenError as exc:
        logger.error("GitHub App private key decode failed: %s", exc)
        return None

    return GitHubAppTokenManager(
        redis_client=redis_client,
        app_id=settings.GH_APP_ID,
        private_key=private_key,
        webhook_secret=settings.GH_APP_WEBHOOK_SECRET,
    )


class GitHubPlugin(BaseVCSPlugin):
    plugin_id = "github"
    display_name = "GitHub"
    category = PluginCategory.VERSION_CONTROL
    icon_url = "/static/plugin-icons/github.svg"
    color = "#181717"
    description = "Version control, pull requests, and webhooks via GitHub App"
    capabilities: Set[PluginCapability] = {
        PluginCapability.APP_INSTALL,
        PluginCapability.WEBHOOKS,
        PluginCapability.FETCH_REPOS,
        PluginCapability.FETCH_BRANCHES,
        PluginCapability.CLONE_REPO,
        PluginCapability.LIST_PULL_REQUESTS,
        PluginCapability.VERIFY_TOKEN,
    }
    credential_policy = CredentialPolicy(
        credential_type=CredentialType.APP_PRIVATE_KEY,
        supports_refresh=True,
        ttl_seconds=3600,
        refresh_threshold_pct=0.15,
        validate_interval=300,
    )
    config_schema: Dict[str, Any] = {}

    # ── VCS interface ─────────────────────────────────

    async def list_repositories(
        self,
        token: str,
        query_params: Mapping[str, str],
    ) -> List[Dict[str, Any]]:
        """List repositories accessible to this installation token.

        Uses ``GET /installation/repositories`` (App-scoped), not
        ``GET /user/repos`` (user-scoped / OAuth).
        """
        out: List[Dict[str, Any]] = []
        url: Optional[str] = f"{API_BASE}/installation/repositories?per_page=100"
        async with httpx.AsyncClient(timeout=30) as c:
            while url:
                r = await c.get(url, headers=_headers(token))
                r.raise_for_status()
                data = r.json()
                repos = data.get("repositories", []) if isinstance(data, dict) else data
                for repo in repos:
                    out.append(
                        {
                            "id": repo.get("id"),
                            "name": repo.get("name"),
                            "full_name": repo.get("full_name"),
                            "private": repo.get("private"),
                            "default_branch": repo.get("default_branch"),
                            "html_url": repo.get("html_url"),
                            "owner": repo.get("owner", {}),
                        }
                    )
                url = r.links.get("next", {}).get("url")
        return out

    async def list_branches(self, token: str, repository: Dict[str, Any]) -> List[Dict[str, Any]]:
        owner = repository.get("owner", "")
        name = repository.get("name", "")
        if isinstance(owner, dict):
            owner = owner.get("login", "")
        if not owner or not name:
            raise ValueError("GitHub repository owner/name missing")
        owner_path = quote(str(owner), safe="")
        name_path = quote(str(name), safe="")
        url = f"{API_BASE}/repos/{owner_path}/{name_path}/branches?per_page=100"
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(url, headers=_headers(token))
            r.raise_for_status()
        return [
            {
                "name": b.get("name"),
                "protected": b.get("protected"),
                "commit": (b.get("commit") or {}).get("sha"),
            }
            for b in r.json()
        ]

    async def list_pull_requests(
        self,
        token: str,
        owner: str,
        repo: str,
        *,
        base: Optional[str] = None,
        state: str = "open",
    ) -> List[Dict[str, Any]]:
        q = f"state={state}"
        if base:
            q += f"&base={base}"
        url = f"{API_BASE}/repos/{owner}/{repo}/pulls?{q}&per_page=100"
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(url, headers=_headers(token))
            r.raise_for_status()
        repo_full_name = f"{owner}/{repo}"
        return [
            {
                "number": pr.get("number"),
                "title": pr.get("title"),
                "state": pr.get("state"),
                "author": (pr.get("user") or {}).get("login"),
                "html_url": pr.get("html_url"),
                # Commit SHA at the tip of the PR branch
                "head_sha": (pr.get("head") or {}).get("sha"),
                # Branch the PR is merging into
                "base_branch": (pr.get("base") or {}).get("ref"),
                # PR source branch name
                "head_ref": (pr.get("head") or {}).get("ref"),
                "draft": pr.get("draft", False),
                "created_at": pr.get("created_at"),
                "updated_at": pr.get("updated_at"),
                "repo_full_name": repo_full_name,
            }
            for pr in r.json()
        ]

    def normalize_repo(self, provider_repo: Dict[str, Any]) -> Dict[str, Any]:
        owner_data = provider_repo.get("owner") or {}
        owner = owner_data.get("login") if isinstance(owner_data, dict) else ""
        visibility = "private" if provider_repo.get("private") else "public"
        return {
            "external_id": str(provider_repo.get("id") or ""),
            "owner": owner or "",
            "name": provider_repo.get("name") or "",
            "full_name": provider_repo.get("full_name") or "",
            "visibility": visibility,
            "default_branch": provider_repo.get("default_branch") or "main",
            "repo_data": provider_repo,
        }

    def get_clone_url(self, repo: Dict[str, Any]) -> str:
        full_name = repo.get("full_name") or ""
        if not full_name:
            raise ValueError("GitHub repository must have 'full_name'")
        return f"https://github.com/{full_name}.git"

    def build_git_auth_env(self, token: Optional[str]) -> Dict[str, str]:
        env: Dict[str, str] = {"GIT_TERMINAL_PROMPT": "0"}
        if not token:
            return env
        encoded = base64.b64encode(f"x-access-token:{token}".encode("utf-8")).decode("utf-8")
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"Authorization: Basic {encoded}"
        return env

    # ── Credential lifecycle ──────────────────────────

    def get_active_installation_ids(self, org_id: int) -> List[int]:
        """Return the list of active GitHub App installation IDs for an org.

        Returns an empty list if the plugin is not connected or has no active
        installations.
        """
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return []
        installations = (row.provider_data or {}).get("installations", [])
        return [i["installation_id"] for i in installations if i.get("status") == "active" and i.get("installation_id")]

    async def ensure_credential_valid(
        self,
        org_id: int,
        *,
        installation_id: Optional[int] = None,
        repo_full_name: Optional[str] = None,
    ) -> CredentialResult:
        """Return a valid installation access token.

        Overrides BasePlugin.  Resolves which installation_id to use
        (explicit > repo-lookup > first active), then delegates to the
        token manager for cache-first token acquisition.

        For on-prem PAT mode: returns the stored PAT directly, bypassing
        installation token resolution entirely.

        The returned ``extras`` dict includes ``installation_id`` so
        callers that need it (e.g. posting reviews to the right repo)
        have the context.
        """
        from core.config import get_settings

        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return CredentialResult(valid=False, error="not_connected")

        # On-prem PAT path: return the decrypted PAT directly as the token.
        # Installation-based token resolution is a cloud-only concept.
        if get_settings().is_on_prem:
            try:
                byo = self._load_secret_config(org_id)
                pat = byo.get("pat")
                if pat:
                    return CredentialResult(valid=True, access_token=pat)
            except Exception as exc:
                logger.warning("ensure_credential_valid: PAT load failed for org %s: %s", org_id, exc)
            return CredentialResult(valid=False, error="pat_not_configured")

        installations = (row.provider_data or {}).get("installations", [])
        active = [i for i in installations if i.get("status") == "active"]
        if not active:
            target_id = None
            if repo_full_name:
                target_id = self._resolve_installation_for_repo(org_id, repo_full_name, [])
            if target_id:
                token_manager = _get_token_manager()
                if not token_manager:
                    return CredentialResult(
                        valid=False,
                        error="github_app_not_configured",
                    )
                try:
                    token = await token_manager.get_installation_token(target_id)
                    logger.info(
                        "Resolved GitHub installation_id=%s for org=%s repo=%s from org_repositories metadata",
                        target_id,
                        org_id,
                        repo_full_name,
                    )
                    return CredentialResult(
                        valid=True,
                        access_token=token,
                        extras={"installation_id": target_id},
                    )
                except Exception as exc:
                    logger.error(
                        "Failed to mint GitHub token from repo metadata org_id=%s repo=%s installation_id=%s: %s",
                        org_id,
                        repo_full_name,
                        target_id,
                        exc,
                    )
            # Fall back to a stored PAT/access_token if no active App installations
            if row.access_token:
                logger.info(
                    "No active GitHub App installations for org %s — using stored access_token (PAT) as fallback",
                    org_id,
                )
                return CredentialResult(valid=True, access_token=row.access_token)
            return CredentialResult(valid=False, error="no_active_installations")

        # Resolve which installation to use
        target_id = installation_id
        if not target_id and repo_full_name:
            target_id = self._resolve_installation_for_repo(org_id, repo_full_name, active)
        if not target_id:
            target_id = active[0]["installation_id"]

        token_manager = _get_token_manager()
        if not token_manager:
            return CredentialResult(
                valid=False,
                error="github_app_not_configured",
            )

        try:
            token = await token_manager.get_installation_token(target_id)
            return CredentialResult(
                valid=True,
                access_token=token,
                extras={"installation_id": target_id},
            )
        except Exception as exc:
            exc_str = str(exc)
            # 404 means the GitHub App was uninstalled — this is a configuration
            # issue, not a code bug. Log at WARNING to avoid Sentry noise.
            if "404" in exc_str or "not found on GitHub" in exc_str or "may have been uninstalled" in exc_str:
                logger.warning(
                    "Failed to get installation token for org_id=%s installation_id=%s: %s",
                    org_id,
                    target_id,
                    exc,
                )
            else:
                logger.error(
                    "Failed to get installation token for org_id=%s installation_id=%s: %s",
                    org_id,
                    target_id,
                    exc,
                )
            # Fall back to a stored PAT/access_token if App token acquisition fails
            if row.access_token:
                logger.info(
                    "App installation token failed for org %s — using stored access_token (PAT) as fallback",
                    org_id,
                )
                return CredentialResult(valid=True, access_token=row.access_token)
            return CredentialResult(valid=False, error=str(exc))

    def _resolve_installation_for_repo(
        self,
        org_id: int,
        repo_full_name: str,
        active_installations: List[Dict[str, Any]],
    ) -> Optional[int]:
        """Find the installation_id that owns a given repo.

        Checks ``org_repositories`` for a matching external_id/full_name,
        then finds which active installation covers that GitHub org.
        Falls back to matching the repo owner prefix against installation
        account_login values.
        """
        try:
            from database.db import get_db_session
            from database.models.project_models import OrgRepository

            with get_db_session() as session:
                row = (
                    session.query(OrgRepository)
                    .filter(
                        OrgRepository.organization_id == org_id,
                        OrgRepository.full_name == repo_full_name,
                        OrgRepository.provider == "github",
                    )
                    .first()
                )
                if row and row.provider_metadata:
                    inst_id = row.provider_metadata.get("installation_id")
                    if inst_id:
                        return int(inst_id)
        except Exception:
            pass

        # Fallback: match repo owner against installation account_login
        if "/" in repo_full_name:
            repo_owner = repo_full_name.split("/")[0].lower()
            for inst in active_installations:
                if inst.get("account_login", "").lower() == repo_owner:
                    return inst["installation_id"]
        return None

    async def validate_credential(self, org_id: int, credential: str) -> bool:
        try:
            result = await self.verify_token_remote(credential)
            return result.get("ok", False)
        except Exception:
            return False

    async def verify_token(self, token: str) -> Dict[str, Any]:
        return await self.verify_token_remote(token)

    async def verify_token_remote(self, token: str) -> Dict[str, Any]:
        """Probe a token against ``GET /installation`` (App token) or ``GET /user``."""
        if not token:
            return {"ok": False, "error": "missing"}
        async with httpx.AsyncClient(timeout=20) as c:
            # Installation tokens (ghs_) work against /installation
            if token.startswith("ghs_"):
                r = await c.get(
                    f"{API_BASE}/installation",
                    headers=_headers(token),
                )
                if r.status_code == 200:
                    data = r.json()
                    return {
                        "ok": True,
                        "installation_id": data.get("id"),
                        "app_id": data.get("app_id"),
                    }
                return {"ok": False, "error": r.text[:200]}
            # Fallback for any other token type
            r = await c.get(f"{API_BASE}/user", headers=_headers(token))
        if r.status_code != 200:
            return {"ok": False, "error": r.text[:200]}
        data = r.json()
        return {
            "ok": True,
            "login": data.get("login"),
            "id": data.get("id"),
        }

    # ── Plugin lifecycle ──────────────────────────────

    async def connect(
        self,
        org_id: int,
        config: dict,
        *,
        user: Optional[dict] = None,
    ) -> dict:
        """Connect (or add another GitHub org) via GitHub App installation.

        ``config`` must contain ``installation_id`` (cloud) or ``pat``
        (on-prem).  On first connect a new ``plugin_configs`` row is created.
        Subsequent calls for the same platform org append to
        ``provider_data.installations[]`` (cloud only).

        No OAuth token needed for cloud.  The plugin validates the
        installation_id against GitHub via a JWT call before storing it.

        For on-prem, ``config`` must contain ``pat``.  The PAT is validated
        against ``GET /user`` and stored encrypted via
        :meth:`_save_secret_config`.
        """
        from core.config import get_settings

        if get_settings().is_on_prem:
            import secrets as _secrets

            import requests

            pat = config.get("pat")
            if not pat:
                raise ValueError("pat is required for on-prem GitHub connection")
            try:
                resp = requests.get(
                    f"{API_BASE}/user",
                    headers={"Authorization": f"Bearer {pat}", "Accept": "application/json"},
                    timeout=10,
                )
                resp.raise_for_status()
            except requests.exceptions.HTTPError as exc:
                status_code = exc.response.status_code if exc.response is not None else 0
                if status_code == 401:
                    return {
                        "status": "error",
                        "error": (
                            "Invalid PAT: GitHub returned 401 Unauthorized. "
                            "Ensure the token is valid and has the required scopes "
                            "(repo, read:org)."
                        ),
                    }
                if status_code == 403:
                    return {
                        "status": "error",
                        "error": (
                            "PAT lacks required permissions: GitHub returned 403 Forbidden. "
                            "Ensure the token has repo and read:org scopes."
                        ),
                    }
                return {
                    "status": "error",
                    "error": f"GitHub API error {status_code}: {exc}",
                }
            except requests.exceptions.RequestException as exc:
                return {
                    "status": "error",
                    "error": f"Failed to reach GitHub API: {exc}",
                }
            user_info = resp.json()
            webhook_secret = _secrets.token_hex(32)
            default_owner = config.get("default_owner", "")

            # Populate provider_data.installations from GitHub App so that
            # ensure_credential_valid() and get_active_installation_ids() work.
            installations_list: list = []
            token_manager = _get_token_manager()
            if token_manager:
                try:
                    app_jwt = token_manager.generate_jwt()
                    inst_resp = requests.get(
                        f"{API_BASE}/app/installations",
                        headers={
                            "Authorization": f"Bearer {app_jwt}",
                            "Accept": "application/vnd.github+json",
                            "X-GitHub-Api-Version": "2022-11-28",
                        },
                        timeout=15,
                    )
                    if inst_resp.status_code == 200:
                        for inst in inst_resp.json():
                            account = inst.get("account") or {}
                            account_login = account.get("login", "")
                            if default_owner and account_login.lower() != default_owner.lower():
                                continue
                            installations_list.append(
                                {
                                    "installation_id": inst["id"],
                                    "account_login": account_login,
                                    "account_id": account.get("id", 0),
                                    "account_type": account.get("type", "Organization"),
                                    "app_id": inst.get("app_id"),
                                    "repository_selection": inst.get("repository_selection"),
                                    "permissions": inst.get("permissions", {}),
                                    "events": inst.get("events", []),
                                    "status": "active",
                                    "suspended_at": inst.get("suspended_at"),
                                    "installed_at": datetime.now(timezone.utc).isoformat(),
                                }
                            )
                    else:
                        logger.warning(
                            "PAT connect org_id=%s: failed to list GitHub App installations (HTTP %s)",
                            org_id,
                            inst_resp.status_code,
                        )
                except Exception as _exc:
                    logger.warning(
                        "PAT connect org_id=%s: could not fetch GitHub App installations: %s",
                        org_id,
                        _exc,
                    )
            else:
                logger.warning(
                    "PAT connect org_id=%s: GitHub App not configured — skipping installations fetch",
                    org_id,
                )

            if not installations_list:
                logger.warning(
                    "PAT connect org_id=%s: no GitHub App installations found%s; "
                    "credential_status may show as invalid until installations are available",
                    org_id,
                    f" matching default_owner={default_owner!r}" if default_owner else "",
                )

            self._save_secret_config(
                org_id,
                secrets={"pat": pat, "webhook_secret": webhook_secret},
                public={
                    "default_owner": default_owner,
                    "github_login": user_info.get("login", ""),
                },
                status="connected",
            )
            # Directly update provider_data and credential_status in the DB.
            # We use a targeted UPDATE rather than persist_connection() to
            # avoid any SQLAlchemy JSON change-detection quirks.
            _pat_login = user_info.get("login", "")
            _pat_provider_data = {"installations": installations_list}
            try:
                from sqlalchemy import update as _sa_update

                from database.db import get_db_session
                from database.models.plugin_config_models import PluginConfig

                with get_db_session() as _sess:
                    _sess.execute(
                        _sa_update(PluginConfig)
                        .where(
                            PluginConfig.org_id == org_id,
                            PluginConfig.plugin_id == self.plugin_id,
                        )
                        .values(
                            provider_data=_pat_provider_data,
                            credential_status="valid",
                            integration_identifier=_pat_login,
                        )
                    )
            except Exception as _exc:
                logger.error(
                    "PAT connect org_id=%s: failed to update provider_data/credential_status: %s",
                    org_id,
                    _exc,
                )
            return {
                "status": "connected",
                "integration_identifier": _pat_login,
                "deployment_mode": "on_prem",
            }

        installation_id = config.get("installation_id")
        if not installation_id:
            return {
                "status": "error",
                "error": "installation_id is required",
            }
        installation_id = int(installation_id)

        token_manager = _get_token_manager()
        if not token_manager:
            return {
                "status": "error",
                "error": (
                    "GitHub App is not configured on this platform. "
                    "Set GH_APP_ID, GH_APP_PRIVATE_KEY, "
                    "GH_APP_WEBHOOK_SECRET, GH_APP_SLUG."
                ),
            }

        # Validate installation exists + fetch details
        try:
            app_jwt = token_manager.generate_jwt()
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.get(
                    f"{API_BASE}/app/installations/{installation_id}",
                    headers={
                        "Authorization": f"Bearer {app_jwt}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                )
            if r.status_code == 404:
                return {
                    "status": "error",
                    "error": (
                        f"GitHub App installation {installation_id} not found. "
                        "Ensure the App is installed on the GitHub org."
                    ),
                }
            if r.status_code != 200:
                return {
                    "status": "error",
                    "error": (f"GitHub API error {r.status_code}: {r.text[:300]}"),
                }
            install_data = r.json()
        except Exception as exc:
            return {
                "status": "error",
                "error": f"Failed to validate installation: {exc}",
            }

        account = install_data.get("account") or {}
        account_login: str = account.get("login", "")
        account_id: int = account.get("id", 0)
        account_type: str = account.get("type", "Organization")

        new_installation = {
            "installation_id": installation_id,
            "account_login": account_login,
            "account_id": account_id,
            "account_type": account_type,
            "app_id": install_data.get("app_id"),
            "repository_selection": install_data.get("repository_selection"),
            "permissions": install_data.get("permissions", {}),
            "events": install_data.get("events", []),
            "status": "active",
            "suspended_at": install_data.get("suspended_at"),
            "installed_at": datetime.now(timezone.utc).isoformat(),
            "installed_by": (user or {}).get("login") or ((user or {}).get("email") if user else None),
        }

        # Load existing plugin_configs row (may already exist for this org)
        existing_row = self._get_plugin_config(org_id)
        existing_provider_data = (existing_row.provider_data if existing_row else None) or {}
        installations: List[dict] = existing_provider_data.get("installations", [])

        # Idempotency: replace if this installation_id already exists
        installations = [i for i in installations if i.get("installation_id") != installation_id]
        installations.append(new_installation)

        # Update integration_identifier for display (comma-joined logins)
        all_logins = ", ".join(
            i["account_login"] for i in installations if i.get("account_login") and i.get("status") == "active"
        )

        # Clear stale error state from previous failed connections so the
        # UI and downstream code don't treat a reconnect as still-errored.
        provider_data = {
            k: v
            for k, v in existing_provider_data.items()
            if k not in ("error", "last_error", "connection_error", "error_message")
        }
        provider_data["installations"] = installations

        db_result = self.persist_connection(
            org_id,
            access_token=None,  # No long-lived token stored
            refresh_token=None,
            token_scope=None,
            integration_identifier=all_logins or account_login,
            provider_data=provider_data,
            connected_by=(user or {}).get("id"),
        )

        # Populate Redis mapping for fast webhook routing
        self._set_installation_map(installation_id, org_id)

        logger.info(
            "GitHub App installation %s (%s) connected to org_id=%s",
            installation_id,
            account_login,
            org_id,
        )

        # Proactively sync repositories for this installation so that any repos
        # that were previously marked inactive (from a prior disconnect) get
        # reactivated immediately, without waiting for a GitHub webhook event.
        # This is especially important for reconnect scenarios where the
        # installation.created webhook may arrive before org_id is mapped.
        try:
            cred = await self.ensure_credential_valid(org_id, installation_id=installation_id)
            if cred.valid:
                repos = await self.list_repositories(cred.access_token, {})
                await self._sync_repos_from_payload(org_id, installation_id, repos, mode="upsert")
                logger.info(
                    "Proactive repo sync: %d repos synced for installation=%s org=%s",
                    len(repos),
                    installation_id,
                    org_id,
                )
        except Exception as exc:  # noqa: BLE001
            # Sync failures must not prevent the connect from succeeding.
            logger.warning(
                "Proactive repo sync failed for installation=%s org=%s: %s",
                installation_id,
                org_id,
                exc,
            )

        try:
            from tasks.github_backfill_tasks import github_backfill_prs

            github_backfill_prs.delay(org_id, installation_id)
            logger.info(
                "Queued GitHub PR backfill for installation=%s org=%s",
                installation_id,
                org_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "GitHub PR backfill enqueue failed for installation=%s org=%s: %s",
                installation_id,
                org_id,
                exc,
            )

        return {
            "status": "connected",
            "plugin_id": self.plugin_id,
            "installation_id": installation_id,
            "github_org": account_login,
            "total_installations": len(installations),
            **db_result,
        }

    async def disconnect(
        self,
        org_id: int,
        *,
        installation_id: Optional[int] = None,
        uninstall_from_provider: bool = False,
    ) -> dict:
        """Disconnect one or all GitHub App installations.

        If ``installation_id`` is given, removes that specific
        installation from ``provider_data.installations[]``.  If the
        last installation is removed, marks the plugin as disconnected.

        If ``installation_id`` is None, all installations are removed
        and the plugin is marked disconnected.

        If ``uninstall_from_provider`` is ``True`` (UI-initiated unlink),
        also call ``DELETE /app/installations/{id}`` on GitHub so the App
        is *actually uninstalled* from the GitHub org — instead of leaving
        it installed (which would otherwise make a subsequent "Install"
        flow from the UI land on GitHub's "already installed" screen).

        Cascade — for every installation being removed we also:

        * Mark matching ``org_repositories`` rows (same ``owner`` as the
          installation's account_login, ``provider='github'``) as
          ``status='inactive'``.
        * Revoke any in-flight Celery analysis tasks and transition active
          ``pr_analysis_runs`` to ``outdated`` so the UI shows them as
          stale rather than stuck in-progress.
        * Mark projects whose repos are *all* inactive as
          ``status='inactive'`` so dashboards hide them.

        Returns a summary dict::

            {
                "disconnected": [installation_id, ...],
                "uninstalled_from_provider": bool,
                "repos_deactivated": int,
                "runs_outdated": int,
                "projects_deactivated": int,
                "plugin_fully_disconnected": bool,
            }
        """
        token_manager = _get_token_manager()
        row = self._get_plugin_config(org_id)
        if not row:
            return {
                "disconnected": [],
                "uninstalled_from_provider": False,
                "repos_deactivated": 0,
                "runs_outdated": 0,
                "projects_deactivated": 0,
                "plugin_fully_disconnected": False,
            }

        provider_data = dict(row.provider_data or {})
        installations: List[dict] = provider_data.get("installations", [])

        # ── "Disconnect All" (no installation_id) ────────────────────────
        # Equivalent to clicking "Unlink" for every connected org.  We
        # iterate all installations, apply the same provider-uninstall +
        # cascade logic used by the per-installation path, then mark the
        # plugin fully disconnected.
        if installation_id is None:
            if not installations:
                self.persist_disconnection(org_id)
                logger.info(
                    "GitHub plugin disconnected for org_id=%s (no installations to remove)",
                    org_id,
                )
                return {
                    "disconnected": [],
                    "uninstalled_from_provider": False,
                    "repos_deactivated": 0,
                    "runs_outdated": 0,
                    "projects_deactivated": 0,
                    "plugin_fully_disconnected": True,
                }

            disconnected_ids: List[int] = []
            provider_uninstalled_any = False
            cascade_totals: dict = {"repos_deactivated": 0, "runs_outdated": 0, "projects_deactivated": 0}

            for inst in installations:
                inst_id = inst.get("installation_id")
                if not inst_id:
                    continue
                disconnected_ids.append(inst_id)

                # Provider-side uninstall (mirrors the per-installation path)
                if uninstall_from_provider and token_manager:
                    try:
                        app_jwt = token_manager.generate_jwt()
                        async with httpx.AsyncClient(timeout=20) as c:
                            resp = await c.delete(
                                f"{API_BASE}/app/installations/{inst_id}",
                                headers={
                                    "Authorization": f"Bearer {app_jwt}",
                                    "Accept": "application/vnd.github+json",
                                    "X-GitHub-Api-Version": "2022-11-28",
                                },
                            )
                        if resp.status_code in (204, 404):
                            provider_uninstalled_any = True
                            logger.info(
                                "GitHub App uninstalled on provider (disconnect-all): installation=%s status=%s",
                                inst_id,
                                resp.status_code,
                            )
                        else:
                            logger.warning(
                                "GitHub uninstall returned %s for installation=%s: %s",
                                resp.status_code,
                                inst_id,
                                resp.text[:200],
                            )
                    except Exception as exc:
                        logger.warning(
                            "Failed to uninstall GitHub App installation=%s: %s",
                            inst_id,
                            exc,
                        )

                # Token-cache + Redis mapping cleanup
                if token_manager:
                    try:
                        await token_manager.invalidate(inst_id)
                    except Exception:
                        pass
                self._del_installation_map(inst_id)

                # Cascade: deactivate repos / runs / projects
                account_login = inst.get("account_login") or ""
                if account_login:
                    c = self._deactivate_affected_resources(org_id, account_login)
                    for k, v in c.items():
                        cascade_totals[k] = cascade_totals.get(k, 0) + v

            # Clear all installation records and mark plugin as disconnected.
            provider_data["installations"] = []
            self.persist_connection(
                org_id,
                integration_identifier="",
                provider_data=provider_data,
            )
            self.persist_disconnection(org_id)
            logger.info(
                "GitHub plugin fully disconnected for org_id=%s "
                "(unlinked %d installation(s), repos_deactivated=%d, runs_outdated=%d)",
                org_id,
                len(disconnected_ids),
                cascade_totals["repos_deactivated"],
                cascade_totals["runs_outdated"],
            )
            return {
                "disconnected": disconnected_ids,
                "uninstalled_from_provider": provider_uninstalled_any,
                "repos_deactivated": cascade_totals["repos_deactivated"],
                "runs_outdated": cascade_totals["runs_outdated"],
                "projects_deactivated": cascade_totals["projects_deactivated"],
                "plugin_fully_disconnected": True,
            }

        # ── "Unlink" (specific installation_id): full removal + cascade ──
        to_remove = [i for i in installations if i.get("installation_id") == installation_id]
        remaining = [i for i in installations if i.get("installation_id") != installation_id]

        # ── Provider-side uninstall ──────────────────────
        # Do this BEFORE mutating local DB so, if GitHub rejects us, we
        # don't leave the platform in a half-disconnected state.  Any
        # failure here is logged but non-fatal (the user can still
        # uninstall manually on GitHub).
        provider_uninstalled = False
        if uninstall_from_provider and token_manager and to_remove:
            for inst in to_remove:
                inst_id = inst.get("installation_id")
                if not inst_id:
                    continue
                try:
                    app_jwt = token_manager.generate_jwt()
                    async with httpx.AsyncClient(timeout=20) as c:
                        resp = await c.delete(
                            f"{API_BASE}/app/installations/{inst_id}",
                            headers={
                                "Authorization": f"Bearer {app_jwt}",
                                "Accept": "application/vnd.github+json",
                                "X-GitHub-Api-Version": "2022-11-28",
                            },
                        )
                    if resp.status_code in (204, 404):
                        # 204 = uninstalled; 404 = already gone — both OK.
                        provider_uninstalled = True
                        logger.info(
                            "GitHub App uninstalled on provider: installation=%s status=%s",
                            inst_id,
                            resp.status_code,
                        )
                    else:
                        logger.warning(
                            "GitHub uninstall returned %s for installation=%s: %s",
                            resp.status_code,
                            inst_id,
                            resp.text[:200],
                        )
                except Exception as exc:
                    logger.warning(
                        "Failed to uninstall GitHub App installation=%s: %s",
                        inst_id,
                        exc,
                    )

        # ── Token cache + Redis mapping cleanup ──────────
        if token_manager and to_remove:
            for inst in to_remove:
                try:
                    await token_manager.invalidate(inst["installation_id"])
                except Exception:
                    pass
        for inst in to_remove:
            self._del_installation_map(inst.get("installation_id"))

        # ── Cascade: deactivate repos / runs / projects ──
        cascade_totals = {
            "repos_deactivated": 0,
            "runs_outdated": 0,
            "projects_deactivated": 0,
        }
        for inst in to_remove:
            account_login = inst.get("account_login") or ""
            if not account_login:
                continue
            c = self._deactivate_affected_resources(org_id, account_login)
            for k, v in c.items():
                cascade_totals[k] = cascade_totals.get(k, 0) + v

        # ── Local DB: update plugin_configs row ──────────
        if remaining:
            # Partial disconnect — keep plugin connected with remaining installs
            provider_data["installations"] = remaining
            all_logins = ", ".join(
                i["account_login"] for i in remaining if i.get("account_login") and i.get("status") == "active"
            )
            self.persist_connection(
                org_id,
                integration_identifier=all_logins,
                provider_data=provider_data,
            )
            fully_disconnected = False
        else:
            # Last installation removed — clear array and flip status → disconnected.
            provider_data["installations"] = []
            self.persist_connection(
                org_id,
                integration_identifier="",
                provider_data=provider_data,
            )
            self.persist_disconnection(org_id)
            fully_disconnected = True
            logger.info(
                "GitHub plugin disconnected for org_id=%s (last installation unlinked)",
                org_id,
            )

        return {
            "disconnected": [i.get("installation_id") for i in to_remove if i.get("installation_id")],
            "uninstalled_from_provider": provider_uninstalled,
            "plugin_fully_disconnected": fully_disconnected,
            **cascade_totals,
        }

    # ── Cascade helpers (repo / run / project deactivation) ──

    def _deactivate_affected_resources(self, org_id: int, account_login: str) -> Dict[str, int]:
        """Mark repos/PR runs/projects affected by an uninstall as inactive.

        Scope: every ``org_repositories`` row belonging to ``org_id`` with
        ``provider='github'`` and ``owner=account_login`` (repos of the
        GitHub org/user whose installation is being removed).

        * Repos → ``status='inactive'``
        * Active PR analysis runs for those repos → revoked + ``outdated``
        * Projects whose repos are now *all* inactive → ``status='inactive'``

        Errors here must not bubble up and block the disconnect — they are
        logged and the partial summary is returned.
        """
        summary = {
            "repos_deactivated": 0,
            "runs_outdated": 0,
            "projects_deactivated": 0,
        }
        try:
            from database.db import get_db_session
            from database.models.organization_models import OrgRepository
            from database.models.pr_analysis_models import (
                ACTIVE_STATUSES,
                PRAnalysisRun,
                PRAnalysisRunStatus,
            )
            from database.models.project_models import Project

            active_status_values = [s.value for s in ACTIVE_STATUSES]

            with get_db_session() as session:
                affected_repos = (
                    session.query(OrgRepository)
                    .filter(
                        OrgRepository.organization_id == org_id,
                        OrgRepository.provider == self.plugin_id,
                        OrgRepository.owner == account_login,
                        OrgRepository.status == "active",
                    )
                    .all()
                )
                project_ids = {r.project_id for r in affected_repos if r.project_id}
                for r in affected_repos:
                    r.status = "inactive"
                summary["repos_deactivated"] = len(affected_repos)

                if project_ids:
                    active_runs = (
                        session.query(PRAnalysisRun)
                        .filter(
                            PRAnalysisRun.project_id.in_(project_ids),
                            PRAnalysisRun.repo_full_name.like(f"{account_login}/%"),
                            PRAnalysisRun.status.in_(active_status_values),
                        )
                        .all()
                    )
                    # Revoke in-flight Celery work so workers don't keep
                    # spending tokens on analyses for a repo we can no
                    # longer authenticate to.
                    try:
                        from services.pr_analysis_service import (
                            _revoke_celery_task,
                        )
                    except Exception:  # pragma: no cover — keeps cascade best-effort
                        _revoke_celery_task = None  # type: ignore[assignment]

                    for run in active_runs:
                        if _revoke_celery_task:
                            _revoke_celery_task(run.celery_task_id, label="pr_analysis")
                            _revoke_celery_task(run.baseline_task_id, label="baseline")
                        run.status = PRAnalysisRunStatus.OUTDATED.value
                        run.error_message = "GitHub App installation was removed; analysis marked outdated."
                    summary["runs_outdated"] = len(active_runs)

                    # Deactivate projects that no longer have any active repos.
                    from database.models.project_models import project_repositories

                    for pid in project_ids:
                        remaining_active = (
                            session.query(OrgRepository)
                            .join(
                                project_repositories,
                                project_repositories.c.repo_id == OrgRepository.id,
                            )
                            .filter(
                                project_repositories.c.project_id == pid,
                                OrgRepository.status == "active",
                            )
                            .count()
                        )
                        if remaining_active == 0:
                            proj = (
                                session.query(Project)
                                .filter(
                                    Project.id == pid,
                                    Project.org_id == org_id,
                                    Project.status == "active",
                                )
                                .first()
                            )
                            if proj:
                                proj.status = "inactive"
                                summary["projects_deactivated"] += 1

                session.flush()
                logger.info(
                    "GitHub cascade-deactivate org=%s account=%s → %s",
                    org_id,
                    account_login,
                    summary,
                )
        except Exception as exc:
            logger.error(
                "Cascade deactivate failed org=%s account=%s: %s",
                org_id,
                account_login,
                exc,
            )
        return summary

    async def health_check(self, org_id: int) -> dict:
        """Check health across all active installations."""
        row = self._get_plugin_config(org_id)
        if not row or row.status != "connected":
            return {
                "healthy": False,
                "plugin_id": self.plugin_id,
                "error": "not_connected",
            }

        installations = (row.provider_data or {}).get("installations", [])
        active = [i for i in installations if i.get("status") == "active"]
        if not active:
            return {
                "healthy": False,
                "plugin_id": self.plugin_id,
                "error": "no_active_installations",
            }

        results = []
        for inst in active:
            inst_id = inst["installation_id"]
            try:
                result = await self.ensure_credential_valid(org_id, installation_id=inst_id)
                results.append(
                    {
                        "installation_id": inst_id,
                        "account_login": inst.get("account_login"),
                        "healthy": result.valid,
                        "error": result.error,
                    }
                )
            except Exception as exc:
                results.append(
                    {
                        "installation_id": inst_id,
                        "account_login": inst.get("account_login"),
                        "healthy": False,
                        "error": str(exc),
                    }
                )

        all_healthy = all(r["healthy"] for r in results)
        any_healthy = any(r["healthy"] for r in results)
        return {
            "healthy": all_healthy,
            "partially_healthy": any_healthy and not all_healthy,
            "plugin_id": self.plugin_id,
            "installations": results,
        }

    # ── Org resolution (webhook hot path) ────────────

    def resolve_org_id(self, payload: dict, headers: dict) -> Optional[int]:
        """Resolve platform org_id from a GitHub App webhook payload.

        Uses ``installation.id`` (present in ALL GitHub App events).

        Lookup order:
        1. Redis cache (sub-ms)
        2. DB — status='connected' (fast JSONB GIN index path)
        3. DB — any status (fallback for partially-connected rows; re-hydrates Redis)

        Returns None if the installation is unknown across all lookup layers.
        """
        installation_id = (payload.get("installation") or {}).get("id")
        if not installation_id:
            logger.debug(
                "resolve_org_id: payload has no installation.id — event=%s",
                headers.get("x-github-event", ""),
            )
            return None

        # ── 1. Redis fast path ───────────────────────────────────────────────
        org_id = self._get_installation_map(installation_id)
        if org_id:
            return org_id

        # ── 2. DB — connected rows only ─────────────────────────────────────
        try:
            from database.db import get_db_session
            from database.repositories.plugin_repo import PluginConfigRepository

            with get_db_session() as session:
                repo = PluginConfigRepository(session)

                row = repo.get_by_nested_provider_data("github", "installation_id", installation_id)
                if row:
                    logger.info(
                        "resolve_org_id: DB hit (connected) installation_id=%s → org_id=%s",
                        installation_id,
                        row.org_id,
                    )
                    self._set_installation_map(installation_id, row.org_id)
                    return row.org_id

                # ── 3. Fallback: any status (handles race / partial connect) ─
                row_any = repo.get_by_nested_provider_data_any_status("github", "installation_id", installation_id)
                if row_any:
                    logger.warning(
                        "resolve_org_id: DB hit but status=%r for installation_id=%s → org_id=%s "
                        "(connection may be incomplete — back-filling Redis map)",
                        row_any.status,
                        installation_id,
                        row_any.org_id,
                    )
                    self._set_installation_map(installation_id, row_any.org_id)
                    return row_any.org_id

        except Exception as exc:
            logger.error(
                "resolve_org_id: DB lookup raised for installation_id=%s: %s",
                installation_id,
                exc,
                exc_info=True,
            )

        # Check whether this is a known-but-unlinked (pending) installation
        try:
            import json as _json

            from core.redis_pool import get_redis

            _redis = get_redis()
            _pending_raw = _redis.get(f"github:pending_installations:{installation_id}")
            if _pending_raw:
                _pending = _json.loads(_pending_raw if isinstance(_pending_raw, str) else _pending_raw.decode())
                logger.warning(
                    "resolve_org_id: installation_id=%s is a PENDING installation "
                    "(account=%s, received_at=%s) — user must complete linking at "
                    "/settings/integrations (POST /v1/plugins/github/connect)",
                    installation_id,
                    _pending.get("account_login", "?"),
                    _pending.get("received_at", "?"),
                )
            else:
                logger.warning(
                    "resolve_org_id: installation_id=%s not found in Redis, DB, or pending store — "
                    "GitHub App was not installed via this platform; install at "
                    "/v1/plugins/github/app/install then complete setup",
                    installation_id,
                )
        except Exception:
            logger.warning(
                "resolve_org_id: installation_id=%s not found in Redis or DB",
                installation_id,
            )
        return None

    # ── Redis helpers for installation -> org mapping ─

    def _set_installation_map(self, installation_id: int, org_id: int, ttl: int = 86400 * 30) -> None:
        try:
            from core.redis_pool import get_redis

            redis = get_redis()
            key = _INSTALL_MAP_KEY.format(installation_id=installation_id)
            redis.set(key, str(org_id), ex=ttl)
        except Exception as exc:
            logger.warning(
                "Could not cache installation_map for %s: %s",
                installation_id,
                exc,
            )

    def _del_installation_map(self, installation_id: Optional[int]) -> None:
        if not installation_id:
            return
        try:
            from core.redis_pool import get_redis

            redis = get_redis()
            key = _INSTALL_MAP_KEY.format(installation_id=installation_id)
            redis.delete(key)
        except Exception:
            pass

    def _get_installation_map(self, installation_id: int) -> Optional[int]:
        try:
            from core.redis_pool import get_redis

            redis = get_redis()
            key = _INSTALL_MAP_KEY.format(installation_id=installation_id)
            val = redis.get(key)
            if val:
                return int(val if isinstance(val, (int, str)) else val.decode())
        except Exception:
            pass
        return None

    # ── On-prem / PAT helpers ─────────────────────────

    def _get_github_auth(self, org_id: int):
        """Return ``("pat", token)`` for on-prem or ``("app", token_manager)`` for cloud."""
        from core.config import get_settings

        if get_settings().is_on_prem:
            byo = self._load_secret_config(org_id)
            pat = byo.get("pat")
            if not pat:
                raise ValueError(f"No PAT configured for org {org_id}")
            return ("pat", pat)
        return ("app", _get_token_manager())

    async def test_connection(self, org_id: int) -> dict:
        """Test the GitHub connection for the given org.

        For on-prem (PAT) mode: calls ``GET /user`` with the stored PAT.
        For cloud (App) mode: delegates to :meth:`health_check`.
        """
        import datetime

        checked_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
        try:
            auth_type, cred = self._get_github_auth(org_id)
            if auth_type == "pat":
                async with httpx.AsyncClient(timeout=10) as client:
                    resp = await client.get(
                        f"{API_BASE}/user",
                        headers={"Authorization": f"Bearer {cred}", "Accept": "application/json"},
                    )
                resp.raise_for_status()
                login = resp.json().get("login", "")
                return {"ok": True, "checked_at": checked_at, "details": f"Authenticated as {login}"}
            else:
                result = await self.health_check(org_id)
                return {
                    "ok": result.get("healthy", False),
                    "checked_at": checked_at,
                    "details": result.get("status", ""),
                }
        except Exception as exc:
            return {"ok": False, "checked_at": checked_at, "details": str(exc)}

    def register_repo_webhook(self, org_id: int, owner: str, repo: str) -> dict:
        """Register a GitHub webhook on ``owner/repo`` pointing at this platform.

        On-prem only — idempotent (returns existing hook if already registered).
        """
        import requests as _req

        from core.config import get_settings

        settings = get_settings()
        if not settings.is_on_prem:
            return {"ok": False, "reason": "not_on_prem"}
        byo = self._load_secret_config(org_id)
        pat = byo.get("pat")
        webhook_secret = byo.get("webhook_secret")
        if not pat or not webhook_secret:
            return {"ok": False, "reason": "not_configured"}

        hook_url = f"{settings.BACKEND_URL}/v1/plugins/github/webhooks/{org_id}"
        headers = {"Authorization": f"Bearer {pat}", "Accept": "application/json"}

        existing_resp = _req.get(
            f"{API_BASE}/repos/{owner}/{repo}/hooks",
            headers=headers,
            timeout=10,
        )
        if existing_resp.ok:
            for hook in existing_resp.json():
                if hook.get("config", {}).get("url") == hook_url:
                    return {"ok": True, "hook_id": hook["id"], "created": False}

        payload = {
            "name": "web",
            "active": True,
            "events": ["push", "pull_request", "pull_request_review"],
            "config": {
                "url": hook_url,
                "content_type": "json",
                "secret": webhook_secret,
            },
        }
        resp = _req.post(
            f"{API_BASE}/repos/{owner}/{repo}/hooks",
            json=payload,
            headers=headers,
            timeout=10,
        )
        resp.raise_for_status()
        hook_data = resp.json()
        return {"ok": True, "hook_id": hook_data["id"], "created": True}

    async def get_setup_assets(self, org_id: int, params: dict) -> dict:
        """Return setup assets for on-prem GitHub PAT configuration."""
        from core.config import get_settings

        settings = get_settings()
        if not settings.is_on_prem:
            return {}
        webhook_url = f"{settings.BACKEND_URL}/v1/plugins/github/webhooks/{org_id}"
        return {
            "webhook_url": webhook_url,
            "create_pat_url": "https://github.com/settings/personal-access-tokens/new",
            "pat_scopes": {
                "required": ["repo", "read:org"],
                "description": (
                    "Fine-grained: repo contents (read), pull requests (read/write), "
                    "webhooks (read/write); org: members (read)"
                ),
            },
        }

    # ── Webhook signature verification (App-level) ───

    def verify_webhook_signature(
        self, body: bytes, headers: Mapping[str, str], org_id: Optional[int] = None
    ) -> tuple[bool, str]:
        """Verify the HMAC-SHA256 signature supplied by GitHub.

        For on-prem (``org_id`` provided): uses the per-org BYO webhook secret
        stored in ``plugin_configs.config.byo.webhook_secret``.

        For cloud (``org_id`` is ``None``): uses the App-level webhook secret
        from the token manager (existing behaviour, unchanged).

        Returns ``(ok, reason)`` where *reason* is one of: ``ok``,
        ``secret_not_set``, ``no_header``, ``bad_format``, ``hmac_mismatch``,
        ``not_configured``.
        """
        if org_id is not None:
            import hashlib
            import hmac as _hmac

            byo = self._load_secret_config(org_id)
            secret = byo.get("webhook_secret")
            if not secret:
                return False, "secret_not_set"
            sig_header = headers.get("x-hub-signature-256", "")
            if not sig_header:
                return False, "no_header"
            if not sig_header.startswith("sha256="):
                return False, "bad_format"
            expected = "sha256=" + _hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
            if _hmac.compare_digest(expected, sig_header):
                return True, "ok"
            return False, "hmac_mismatch"

        tm = _get_token_manager()
        if not tm:
            return False, "not_configured"
        sig = headers.get("x-hub-signature-256", "")
        return tm.verify_webhook_signature(body, sig)

    def get_app_install_url(self) -> str:
        """Return the GitHub App install URL for the configured App slug."""
        from core.config import get_settings

        settings = get_settings()
        if not settings.GH_APP_SLUG:
            raise ValueError(
                "GH_APP_SLUG is not configured. Set it to the GitHub App slug from https://github.com/apps/{slug}."
            )
        return f"https://github.com/apps/{settings.GH_APP_SLUG}/installations/new"

    def get_app_manage_url(self, installation: dict) -> Optional[str]:
        """Return the GitHub URL for managing a specific App installation.

        For **Organization** installations:
        ``https://github.com/organizations/{login}/settings/installations/{id}``
        For **User** installations:
        ``https://github.com/settings/installations/{id}``

        Returns ``None`` if required fields are missing.
        """
        inst_id = installation.get("installation_id") or installation.get("id")
        account_login = installation.get("account_login")
        account_type = (installation.get("account_type") or "Organization").lower()
        if not inst_id:
            return None
        if account_type == "organization" and account_login:
            return f"https://github.com/organizations/{account_login}/settings/installations/{inst_id}"
        return f"https://github.com/settings/installations/{inst_id}"

    async def list_app_installations(self, org_id: int) -> List[dict]:
        """List all GitHub App installations visible to this platform.

        Queries ``GET /app/installations`` using the App JWT.  For each
        installation we look up the Redis installation→org mapping (set by
        ``connect``) to report whether it's already linked to a platform org.

        This is used as a fallback linking flow on the frontend when the
        provider's Setup URL webhook did not fire (e.g. local dev where
        GitHub cannot reach ``localhost``).  Users can then pick an
        installation and link it explicitly.
        """
        token_manager = _get_token_manager()
        if not token_manager:
            logger.warning("list_app_installations called but GitHub App not configured")
            return []

        try:
            app_jwt = token_manager.generate_jwt()
            async with httpx.AsyncClient(timeout=20) as c:
                r = await c.get(
                    f"{API_BASE}/app/installations",
                    headers={
                        "Authorization": f"Bearer {app_jwt}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28",
                    },
                )
            if r.status_code != 200:
                logger.warning(
                    "GitHub /app/installations returned %s: %s",
                    r.status_code,
                    r.text[:200],
                )
                return []
            installs = r.json() or []
        except Exception as exc:
            logger.warning("Failed to list GitHub App installations: %s", exc)
            return []

        # Build a DB-backed fallback lookup so we still know which installations
        # are linked to which org even if the Redis install_map was evicted.
        # We scan the current org's plugin_configs row; for cross-org visibility
        # we rely on the Redis map (fast path) only.
        current_org_linked_ids: set = set()
        try:
            row = self._get_plugin_config(org_id)
            if row and row.provider_data:
                for inst in row.provider_data.get("installations") or []:
                    iid = inst.get("installation_id")
                    if iid:
                        current_org_linked_ids.add(int(iid))
        except Exception as exc:
            logger.debug("DB fallback for list_app_installations failed: %s", exc)

        result: List[dict] = []
        for inst in installs:
            inst_id = inst.get("id")
            if not inst_id:
                continue
            inst_id_int = int(inst_id)
            account = inst.get("account") or {}
            linked_org = self._get_installation_map(inst_id_int)
            linked_current = linked_org == org_id or inst_id_int in current_org_linked_ids
            # Self-heal: if the DB says this install is linked to the current
            # org but the Redis map is missing, restore the mapping so webhook
            # routing continues to work.
            if linked_current and linked_org != org_id:
                self._set_installation_map(inst_id_int, org_id)
                linked_org = org_id
            item = {
                "installation_id": inst_id_int,
                "account_login": account.get("login", ""),
                "account_id": account.get("id", 0),
                "account_type": account.get("type", "Organization"),
                "repository_selection": inst.get("repository_selection"),
                "permissions": inst.get("permissions", {}),
                "events": inst.get("events", []),
                "suspended_at": inst.get("suspended_at"),
                "html_url": (account.get("html_url") or ""),
                "avatar_url": (account.get("avatar_url") or ""),
                "linked_to_org_id": linked_org,
                "linked_to_current_org": linked_current,
            }
            item["manage_url"] = self.get_app_manage_url(item)
            result.append(item)
        return result

    # ── Installation lifecycle — private helpers ──────

    async def _handle_installation_lifecycle(self, org_id: Optional[int], payload: dict, action: str) -> dict:
        """Handle ``installation`` webhook events."""
        installation = payload.get("installation") or {}
        installation_id: int = installation.get("id", 0)
        account = installation.get("account") or {}
        account_login: str = account.get("login", "")

        if action == "created":
            if org_id is None:
                logger.warning(
                    "installation.created for %s (id=%s) — no platform org found; stored as pending.",
                    account_login,
                    installation_id,
                )
                self._store_pending_installation(payload)
                return {
                    "_skip_persist": True,
                    "status": "pending_link",
                    "installation_id": installation_id,
                    "account": account_login,
                }
            await self.connect(org_id, {"installation_id": installation_id})
            repos = payload.get("repositories", [])
            if repos:
                await self._sync_repos_from_payload(org_id, installation_id, repos)
            logger.info(
                "installation.created: installation=%s account=%s org_id=%s",
                installation_id,
                account_login,
                org_id,
            )
            return {
                "_skip_persist": True,
                "status": "connected",
                "installation_id": installation_id,
            }

        if action == "deleted":
            if org_id is None:
                logger.warning(
                    "installation.deleted for %s (id=%s) — no platform org found",
                    account_login,
                    installation_id,
                )
                return {
                    "_skip_persist": True,
                    "status": "skipped",
                    "reason": "unknown_installation",
                }
            await self.disconnect(org_id, installation_id=installation_id)
            logger.info(
                "installation.deleted: installation=%s org_id=%s",
                installation_id,
                org_id,
            )
            return {
                "_skip_persist": True,
                "status": "disconnected",
                "installation_id": installation_id,
            }

        if action in ("suspend", "unsuspend"):
            if org_id is None:
                return {"_skip_persist": True, "status": "skipped", "reason": "unknown_installation"}
            new_status = "suspended" if action == "suspend" else "active"
            suspended_at = installation.get("suspended_at") if action == "suspend" else None
            self._update_installation_status(org_id, installation_id, new_status, suspended_at)
            if action == "suspend":
                tm = _get_token_manager()
                if tm:
                    try:
                        await tm.invalidate(installation_id)
                    except Exception:
                        pass
            logger.info(
                "installation.%s: installation=%s org_id=%s",
                action,
                installation_id,
                org_id,
            )
            return {
                "_skip_persist": True,
                "status": f"installation_{action}ed",
                "installation_id": installation_id,
            }

        if action == "new_permissions_accepted":
            if org_id:
                self._update_installation_permissions(org_id, installation_id, installation.get("permissions", {}))
            return {"_skip_persist": True, "status": "permissions_updated", "installation_id": installation_id}

        return {"_skip_persist": True, "status": "ignored", "action": action}

    async def _handle_installation_repos(self, org_id: Optional[int], payload: dict, action: str) -> dict:
        """Handle ``installation_repositories`` webhook events."""
        installation = payload.get("installation") or {}
        installation_id: int = installation.get("id", 0)

        if org_id is None:
            return {"_skip_persist": True, "status": "skipped", "reason": "unknown_installation"}

        if action == "added":
            repos = payload.get("repositories_added", [])
            await self._sync_repos_from_payload(org_id, installation_id, repos, mode="add")
            logger.info(
                "installation_repositories.added: %d repos, installation=%s org_id=%s",
                len(repos),
                installation_id,
                org_id,
            )
            return {"_skip_persist": True, "status": "repos_added", "count": len(repos)}

        if action == "removed":
            repos = payload.get("repositories_removed", [])
            self._remove_repos_from_org(org_id, repos)
            logger.info(
                "installation_repositories.removed: %d repos, installation=%s org_id=%s",
                len(repos),
                installation_id,
                org_id,
            )
            return {"_skip_persist": True, "status": "repos_removed", "count": len(repos)}

        return {"_skip_persist": True, "status": "ignored", "action": action}

    async def _handle_installation_target(self, org_id: Optional[int], payload: dict, action: str) -> dict:
        """Handle ``installation_target`` webhook events (e.g. org renamed)."""
        installation = payload.get("installation") or {}
        installation_id: int = installation.get("id", 0)
        new_account = payload.get("account") or {}
        new_login: str = new_account.get("login", "")
        changes = payload.get("changes") or {}
        old_login: str = (changes.get("login") or {}).get("from", "")

        if action == "renamed" and org_id and new_login:
            self._rename_installation_account(org_id, installation_id, new_login, old_login)
            logger.info(
                "installation_target.renamed: %s -> %s installation=%s org_id=%s",
                old_login,
                new_login,
                installation_id,
                org_id,
            )
            return {
                "_skip_persist": True,
                "status": "account_renamed",
                "from": old_login,
                "to": new_login,
            }

        return {"_skip_persist": True, "status": "ignored", "action": action}

    def _update_installation_status(
        self,
        org_id: int,
        installation_id: int,
        status: str,
        suspended_at: Optional[str],
    ) -> None:
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        try:
            with get_db_session() as session:
                row = PluginConfigRepository(session).get_for_org(org_id, self.plugin_id)
                if not row:
                    return
                provider_data = dict(row.provider_data or {})
                installations = provider_data.get("installations", [])
                changed = False
                for inst in installations:
                    if inst.get("installation_id") == installation_id:
                        inst["status"] = status
                        if suspended_at is not None:
                            inst["suspended_at"] = suspended_at
                        elif status == "active":
                            inst["suspended_at"] = None
                        changed = True
                        break
                if changed:
                    row.provider_data = {**provider_data, "installations": installations}
                    any_active = any(i.get("status") == "active" for i in installations)
                    any_suspended = any(i.get("status") == "suspended" for i in installations)
                    if any_active and any_suspended:
                        row.credential_status = "partially_suspended"
                    elif any_active:
                        row.credential_status = "valid"
                    elif any_suspended:
                        row.credential_status = "suspended"
                    session.flush()
        except Exception as exc:
            logger.error(
                "Failed to update installation status org=%s inst=%s: %s",
                org_id,
                installation_id,
                exc,
            )

    def _update_installation_permissions(self, org_id: int, installation_id: int, permissions: dict) -> None:
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        try:
            with get_db_session() as session:
                row = PluginConfigRepository(session).get_for_org(org_id, self.plugin_id)
                if not row:
                    return
                provider_data = dict(row.provider_data or {})
                installations = provider_data.get("installations", [])
                for inst in installations:
                    if inst.get("installation_id") == installation_id:
                        inst["permissions"] = permissions
                        break
                row.provider_data = {**provider_data, "installations": installations}
                session.flush()
        except Exception as exc:
            logger.error("Failed to update installation permissions org=%s: %s", org_id, exc)

    def _rename_installation_account(self, org_id: int, installation_id: int, new_login: str, old_login: str) -> None:
        from database.db import get_db_session
        from database.repositories.plugin_repo import PluginConfigRepository

        try:
            with get_db_session() as session:
                row = PluginConfigRepository(session).get_for_org(org_id, self.plugin_id)
                if not row:
                    return
                provider_data = dict(row.provider_data or {})
                installations = provider_data.get("installations", [])
                for inst in installations:
                    if inst.get("installation_id") == installation_id:
                        inst["account_login"] = new_login
                        break
                row.provider_data = {**provider_data, "installations": installations}
                row.integration_identifier = ", ".join(
                    i["account_login"] for i in installations if i.get("account_login") and i.get("status") == "active"
                )
                session.flush()
        except Exception as exc:
            logger.error("Failed to rename installation account org=%s: %s", org_id, exc)

    async def _sync_repos_from_payload(
        self,
        org_id: int,
        installation_id: int,
        repos: list,
        mode: str = "upsert",
    ) -> None:
        if not repos:
            return
        from database.db import get_db_session
        from database.models.organization_models import OrgRepository

        try:
            with get_db_session() as session:
                for repo in repos:
                    full_name: str = repo.get("full_name", "")
                    external_id: str = str(repo.get("id", ""))
                    if not full_name or not external_id:
                        continue
                    parts = full_name.split("/", 1)
                    owner = parts[0] if len(parts) == 2 else ""
                    name = parts[1] if len(parts) == 2 else full_name
                    existing = (
                        session.query(OrgRepository)
                        .filter(
                            OrgRepository.organization_id == org_id,
                            OrgRepository.external_id == external_id,
                            OrgRepository.provider == self.plugin_id,
                        )
                        .first()
                    )
                    if existing:
                        existing.full_name = full_name
                        existing.name = name
                        existing.owner = owner
                        # Reactivate if previously deactivated (e.g. after GitHub App
                        # was removed and re-installed).
                        if existing.status == "inactive":
                            existing.status = "active"
                            logger.info(
                                "Reactivated previously inactive repo %s for org=%s",
                                full_name,
                                org_id,
                            )
                            # Also reactivate the project linked to this repo if it
                            # became inactive solely because all its repos were inactive.
                            if existing.project_id:
                                _maybe_reactivate_project(session, existing.project_id, org_id)
                        existing.provider_metadata = {
                            **(existing.provider_metadata or {}),
                            "installation_id": installation_id,
                        }
                    else:
                        session.add(
                            OrgRepository(
                                organization_id=org_id,
                                provider=self.plugin_id,
                                external_id=external_id,
                                name=name,
                                owner=owner,
                                full_name=full_name,
                                status="active",
                                visibility="private" if repo.get("private") else "public",
                                provider_metadata={"installation_id": installation_id},
                            )
                        )
                session.flush()
                logger.info(
                    "Synced %d repos for org_id=%s installation=%s",
                    len(repos),
                    org_id,
                    installation_id,
                )
        except Exception as exc:
            logger.error(
                "Failed to sync repos org=%s installation=%s: %s",
                org_id,
                installation_id,
                exc,
            )

    def _remove_repos_from_org(self, org_id: int, repos: list) -> None:
        if not repos:
            return
        from database.db import get_db_session
        from database.models.organization_models import OrgRepository

        try:
            with get_db_session() as session:
                for repo in repos:
                    external_id = str(repo.get("id", ""))
                    if not external_id:
                        continue
                    row = (
                        session.query(OrgRepository)
                        .filter(
                            OrgRepository.organization_id == org_id,
                            OrgRepository.external_id == external_id,
                            OrgRepository.provider == self.plugin_id,
                        )
                        .first()
                    )
                    if row:
                        row.provider_metadata = {
                            **(row.provider_metadata or {}),
                            "removed_at": datetime.now(timezone.utc).isoformat(),
                            "removal_reason": "installation_repositories.removed",
                        }
                session.flush()
        except Exception as exc:
            logger.error("Failed to remove repos for org=%s: %s", org_id, exc)

    def _store_pending_installation(self, payload: dict) -> None:
        installation = payload.get("installation") or {}
        installation_id = installation.get("id")
        account = (installation.get("account") or {}).get("login", "unknown")
        try:
            import json as _json

            from core.redis_pool import get_redis

            redis = get_redis()
            redis.set(
                f"github:pending_installations:{installation_id}",
                _json.dumps(
                    {
                        "installation_id": installation_id,
                        "account_login": account,
                        "received_at": datetime.now(timezone.utc).isoformat(),
                    }
                ),
                ex=86400 * 7,
            )
        except Exception as exc:
            logger.warning("Could not store pending installation %s: %s", installation_id, exc)

    # ── Webhook event handling ────────────────────────

    _EVENT_CATEGORY_MAP = {
        "push": "commit",
        "pull_request": "pull_request",
        "pull_request_review": "pull_request",
        "issues": "issue",
        "issue_comment": "issue",
        "release": "release",
        "deployment": "deployment",
        "deployment_status": "deployment",
        "workflow_run": "ci",
        "workflow_job": "ci",
        "check_run": "ci",
        "check_suite": "ci",
        "create": "repository",
        "delete": "repository",
        "repository": "repository",
        "member": "repository",
        "organization": "repository",
        "ping": "system",
        "installation": "system",
        "installation_repositories": "system",
        "installation_target": "system",
        "code_scanning_alert": "security_alert",
        "dependabot_alert": "security_alert",
        "secret_scanning_alert": "security_alert",
    }

    async def handle_webhook(
        self,
        org_id: Optional[int],
        payload: dict,
        headers: dict,
    ) -> dict:
        """Process inbound GitHub App webhook events.

        Installation lifecycle events (``installation``,
        ``installation_repositories``, ``installation_target``) are handled
        immediately by the plugin itself and return ``_skip_persist=True`` so
        the generic route does not persist them as ``WebhookEvent`` rows or
        dispatch them to Celery.

        All other events are normalised to the UnifiedEventContract schema and
        returned for the generic route to persist + dispatch.

        ``org_id`` is ``Optional`` because lifecycle events can arrive before
        an installation has been linked to a platform org.
        """
        event = headers.get("x-github-event", "unknown")
        action = payload.get("action", "")

        # ── Installation lifecycle — handled internally, no Celery dispatch ──
        if event == "installation":
            return await self._handle_installation_lifecycle(org_id, payload, action)
        if event == "installation_repositories":
            return await self._handle_installation_repos(org_id, payload, action)
        if event == "installation_target":
            return await self._handle_installation_target(org_id, payload, action)
        delivery = headers.get("x-github-delivery", "")

        repo_data = payload.get("repository") or {}
        repo_full = repo_data.get("full_name", "")
        sender = (payload.get("sender") or {}).get("login", "")
        org_data = payload.get("organization") or {}
        installation_data = payload.get("installation") or {}

        category = self._EVENT_CATEGORY_MAP.get(event, "other")
        event_type = f"{category}.{action}" if action else category
        external_id = delivery
        metadata: Dict[str, Any] = {
            "delivery_id": delivery,
            "repository": repo_full,
            "repo_full_name": repo_full,
            "organization": org_data.get("login", ""),
            "sender": sender,
            "installation_id": installation_data.get("id"),
        }

        if event == "push":
            metadata["ref"] = payload.get("ref", "")
            metadata["before"] = payload.get("before", "")
            metadata["after"] = payload.get("after", "")
            commits = payload.get("commits") or []
            metadata["commit_count"] = len(commits)
            metadata["head_commit"] = (payload.get("head_commit") or {}).get("id", "")

        elif event == "pull_request":
            pr = payload.get("pull_request") or {}
            external_id = str(pr.get("number", ""))
            metadata["title"] = pr.get("title", "")
            metadata["pr_number"] = pr.get("number")
            metadata["pr_url"] = pr.get("html_url", "")
            metadata["pr_state"] = pr.get("state", "")
            # Store under both keys so webhook_tasks can find it regardless of which it reads
            author_login = (pr.get("user") or {}).get("login", "")
            metadata["author"] = author_login
            metadata["pr_author"] = author_login
            metadata["source_branch"] = (pr.get("head") or {}).get("ref", "")
            metadata["target_branch"] = (pr.get("base") or {}).get("ref", "")
            # head_sha is required by dispatch_pr_analysis — extract from head.sha
            metadata["head_sha"] = (pr.get("head") or {}).get("sha", "") or ""
            metadata["merged"] = pr.get("merged", False)

        elif event == "pull_request_review":
            review = payload.get("review") or {}
            pr = payload.get("pull_request") or {}
            external_id = str(pr.get("number", ""))
            metadata["review_state"] = review.get("state", "")
            metadata["reviewer"] = (review.get("user") or {}).get("login", "")
            metadata["pr_number"] = pr.get("number")

        elif event in ("workflow_run", "workflow_job"):
            wf = payload.get(event) or {}
            metadata["workflow_name"] = wf.get("name", "")
            metadata["conclusion"] = wf.get("conclusion", "")
            metadata["workflow_status"] = wf.get("status", "")

        elif event in ("check_run", "check_suite"):
            obj = payload.get(event) or {}
            metadata["check_name"] = obj.get("name", "")
            metadata["conclusion"] = obj.get("conclusion", "")
            metadata["check_status"] = obj.get("status", "")
            prs = obj.get("pull_requests") or []
            if prs:
                metadata["pr_number"] = prs[0].get("number")
                metadata["pr_numbers"] = [p.get("number") for p in prs if p.get("number")]

        elif event == "release":
            rel = payload.get("release") or {}
            metadata["tag_name"] = rel.get("tag_name", "")
            metadata["release_name"] = rel.get("name", "")
            metadata["prerelease"] = rel.get("prerelease", False)

        elif event in ("create", "delete"):
            metadata["ref_type"] = payload.get("ref_type", "")
            metadata["ref"] = payload.get("ref", "")

        elif event in ("deployment", "deployment_status"):
            dep = payload.get("deployment") or {}
            metadata["environment"] = dep.get("environment", "")
            # Canonical keys consumed by tasks/webhook_tasks._handle_deployment_event
            metadata["sha"] = dep.get("sha") or dep.get("ref", "")
            metadata["ref"] = dep.get("ref", "")
            metadata["deploy_ref"] = dep.get("ref", "")
            if event == "deployment_status":
                ds = payload.get("deployment_status") or {}
                metadata["state"] = ds.get("state", "")
                metadata["deploy_state"] = ds.get("state", "")
                metadata["target_url"] = ds.get("target_url", "")

        elif event == "issues":
            issue = payload.get("issue") or {}
            external_id = str(issue.get("number", ""))
            metadata["issue_number"] = issue.get("number")
            metadata["issue_title"] = issue.get("title", "")

        elif event == "issue_comment":
            issue = payload.get("issue") or {}
            external_id = str(issue.get("number", ""))
            metadata["issue_number"] = issue.get("number")
            comment = payload.get("comment") or {}
            metadata["commenter"] = (comment.get("user") or {}).get("login", "")

        elif event in (
            "code_scanning_alert",
            "dependabot_alert",
            "secret_scanning_alert",
        ):
            alert = payload.get("alert") or {}
            external_id = str(alert.get("number", ""))
            metadata["alert_number"] = alert.get("number")
            metadata["alert_state"] = alert.get("state", "")
            rule = alert.get("rule") or {}
            metadata["alert_severity"] = rule.get("severity", "")

        elif event == "ping":
            metadata["zen"] = payload.get("zen", "")
            metadata["hook_id"] = payload.get("hook_id")

        elif event == "member":
            metadata["member"] = (payload.get("member") or {}).get("login", "")

        elif event == "repository":
            metadata["repo_action"] = action

        elif event == "organization":
            metadata["membership"] = (payload.get("membership") or {}).get("role", "")

        result = {
            "status": "processed",
            "category": category,
            "event_type": event_type,
            "source": self.plugin_id,
            "external_id": external_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "metadata": metadata,
            "raw_payload": payload,
        }

        # ── Brain bridge (additive, BRAIN_ENABLED-gated) ──
        try:
            from services.brain_bridge.client import bridge_producer as _bridge_producer
            from services.brain_bridge.flags import flags as _brain_flags

            if _brain_flags.enabled:
                if event not in {"push", "pull_request", "pull_request_review"}:
                    return result

                # Normalize kind so downstream extractors (code_extractor) match
                brain_kind = event_type or event
                if event == "push":
                    brain_kind = "push"
                elif event == "pull_request":
                    if action in ("opened", "reopened"):
                        brain_kind = "pr_open"
                    elif action == "synchronize":
                        brain_kind = "pr_update"
                    elif action == "closed":
                        brain_kind = "pull_request_closed"
                elif event == "pull_request_review":
                    brain_kind = "pr_review"

                pr_obj = payload.get("pull_request") or {}
                head_commit = payload.get("head_commit") if isinstance(payload.get("head_commit"), dict) else {}
                commit_message = str(head_commit.get("message") or "").strip()
                commit_title = commit_message.splitlines()[0] if commit_message else ""
                brain_files: list[dict] = []
                brain_diff = ""
                brain_head_sha = metadata.get("head_sha") or payload.get("after") or metadata.get("head_commit") or ""
                brain_change_id = f"chg_gh_{brain_head_sha[:16]}" if brain_head_sha else None

                # For PR and push events, fetch diff + file patches from GitHub API.
                if event == "push" and repo_full:
                    try:
                        brain_diff, brain_files = await self._fetch_push_diff_for_brain(
                            repo_full,
                            payload.get("after") or metadata.get("after"),
                            payload.get("commits") or [],
                            installation_data.get("id"),
                        )
                    except Exception:
                        logger.warning(
                            "brain_bridge: push diff fetch failed, emitting without enrichment",
                            exc_info=True,
                        )
                elif event == "pull_request" and action in (
                    "opened",
                    "reopened",
                    "synchronize",
                ):
                    pr_number = pr_obj.get("number")
                    if pr_number and repo_full:
                        try:
                            brain_diff, brain_files = await self._fetch_pr_diff_for_brain(
                                repo_full,
                                pr_number,
                                installation_data.get("id"),
                            )
                        except Exception:
                            logger.warning(
                                "brain_bridge: diff fetch failed, emitting without enrichment",
                                exc_info=True,
                            )

                brain_payload = {
                    "kind": brain_kind,
                    "event_kind": event_type or event,
                    "org_id": org_id or 0,
                    "change_id": brain_change_id,
                    "change_id_confidence": 1.0 if brain_change_id else 0.0,
                    "repo": repo_full,
                    "pull_request": pr_obj or None,
                    "review": payload.get("review"),
                    "alert": payload.get("alert"),
                    "ref": payload.get("ref"),
                    "actor": sender,
                    "title": pr_obj.get("title") or commit_title,
                    "summary": pr_obj.get("title") or commit_title,
                    "commit_message": commit_message,
                    "files": brain_files or metadata.get("files") or [],
                    "diff": brain_diff,
                    "pr_body": (pr_obj.get("body") or "")[:4096],
                    "head_sha": brain_head_sha,
                    "commit_sha": brain_head_sha,
                    "event_time": result["timestamp"],
                    "raw": payload,
                }
                producer = await _bridge_producer()
                if producer:
                    await producer.send_and_wait("raw.git", value=dict(brain_payload), key=org_id or 0)
                    logger.info(
                        "brain_bridge: emitted to raw.git org_id=%s kind=%s repo=%s files=%d diff_bytes=%d",
                        org_id,
                        brain_kind,
                        repo_full,
                        len(brain_files),
                        len(brain_diff),
                    )
                else:
                    logger.warning("brain_bridge: producer unavailable, skipping emit")
        except Exception:
            logger.warning("brain_bridge github fork-emit failed", exc_info=True)

        return result

    # ── Brain diff enrichment ────────────────────────

    _BRAIN_DIFF_MAX_BYTES = 50_000

    async def _fetch_push_diff_for_brain(
        self,
        repo_full: str,
        commit_sha: str | None,
        commits: list[dict] | None,
        installation_id: int | None,
    ) -> tuple[str, list[dict]]:
        """Fetch changed files for a push event so Brain can materialize CodeAtoms."""
        if not installation_id or not commit_sha:
            return "", []

        tm = _get_token_manager()
        if tm is None:
            return "", []
        token = await tm.get_installation_token(installation_id)
        if not token:
            return "", []

        owner, repo = repo_full.split("/", 1) if "/" in repo_full else (repo_full, "")
        touched: set[str] = set()
        for commit in commits or []:
            if not isinstance(commit, dict):
                continue
            for key in ("added", "modified", "removed"):
                for path in commit.get(key) or []:
                    if path:
                        touched.add(str(path))

        files: list[dict] = []
        diff = ""
        async with httpx.AsyncClient(timeout=10) as client:
            commit_resp = await client.get(
                f"{API_BASE}/repos/{owner}/{repo}/commits/{commit_sha}",
                headers=_headers(token),
            )
            if commit_resp.status_code == 200:
                data = commit_resp.json()
                for f in data.get("files") or []:
                    path = f.get("filename") or ""
                    if path:
                        touched.add(path)
                    patch = f.get("patch") or ""
                    added_lines = "\n".join(
                        line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++")
                    )
                    files.append(
                        {
                            "path": path,
                            "content": added_lines[:4096],
                            "patch": patch[:4096],
                            "change_type": f.get("status", "modified"),
                            "additions": f.get("additions", 0),
                            "deletions": f.get("deletions", 0),
                        }
                    )
                diff = "\n".join(f.get("patch") or "" for f in data.get("files") or [] if f.get("patch"))[
                    : self._BRAIN_DIFF_MAX_BYTES
                ]

        if files:
            return diff, files
        return "", [{"path": path, "content": "", "change_type": "modified"} for path in sorted(touched)[:50]]

    async def _fetch_pr_diff_for_brain(
        self,
        repo_full: str,
        pr_number: int,
        installation_id: int | None,
    ) -> tuple[str, list[dict]]:
        """Fetch PR diff and per-file patches for Brain ingestion.

        Returns (unified_diff, files) where files is a list of dicts:
        ``{"path": "...", "content": "...", "change_type": "added|modified|removed"}``.
        Content is the added-lines view of each file's patch (for function extraction).
        The unified diff is truncated to ``_BRAIN_DIFF_MAX_BYTES``.
        """
        if not installation_id:
            return "", []

        tm = _get_token_manager()
        if tm is None:
            return "", []
        token = await tm.get_installation_token(installation_id)
        if not token:
            return "", []

        owner, repo = repo_full.split("/", 1) if "/" in repo_full else (repo_full, "")
        files: list[dict] = []

        async with httpx.AsyncClient(timeout=10) as client:
            files_resp = await client.get(
                f"{API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}/files",
                headers=_headers(token),
                params={"per_page": 100},
            )
            if files_resp.status_code == 200:
                for f in files_resp.json():
                    patch = f.get("patch") or ""
                    added_lines = "\n".join(
                        line[1:] for line in patch.splitlines() if line.startswith("+") and not line.startswith("+++")
                    )
                    files.append(
                        {
                            "path": f.get("filename", ""),
                            "content": added_lines[:4096],
                            "patch": patch[:4096],
                            "change_type": f.get("status", "modified"),
                            "additions": f.get("additions", 0),
                            "deletions": f.get("deletions", 0),
                        }
                    )

            diff_headers = {**_headers(token), "Accept": "application/vnd.github.v3.diff"}
            diff_resp = await client.get(
                f"{API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}",
                headers=diff_headers,
            )
            diff = diff_resp.text[: self._BRAIN_DIFF_MAX_BYTES] if diff_resp.status_code == 200 else ""

        return diff, files

    # ── PR review ─────────────────────────────────────

    _REVIEW_EVENT_MAP = {
        "approve": "APPROVE",
        "comment": "COMMENT",
        "request_changes": "REQUEST_CHANGES",
    }

    @staticmethod
    def _is_own_pr_error(response_body: Dict[str, Any]) -> bool:
        """Return True when GitHub rejected because token owner is PR author."""
        errors = response_body.get("errors") or []
        for err in errors:
            msg = err if isinstance(err, str) else err.get("message", "")
            if "request changes on your own pull request" in msg.lower():
                return True
        return False

    # ── Phase 2: Metrics Engine operations ──────────────────────────────────

    async def get_pr_reviews(
        self,
        token: str,
        owner: str,
        repo: str,
        pr_number: int,
    ) -> List[Dict[str, Any]]:
        """Fetch the review timeline for a GitHub pull request."""
        url = f"{API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}/reviews?per_page=100"
        reviews: List[Dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                while url:
                    r = await c.get(url, headers=_headers(token))
                    if r.status_code != 200:
                        logger.warning(
                            "get_pr_reviews: %s/%s #%s HTTP %s: %s",
                            owner,
                            repo,
                            pr_number,
                            r.status_code,
                            r.text[:300],
                        )
                        break
                    for item in r.json():
                        reviews.append(
                            {
                                "reviewer": (item.get("user") or {}).get("login", "unknown"),
                                "state": (item.get("state") or "").lower(),
                                "submitted_at": item.get("submitted_at", ""),
                                "body": item.get("body"),
                                "comments_count": 0,
                            }
                        )
                    url = r.links.get("next", {}).get("url")
        except Exception as exc:
            logger.warning("get_pr_reviews: %s/%s #%s error: %s", owner, repo, pr_number, exc)
        return reviews

    async def get_deployment_events(
        self,
        token: str,
        owner: str,
        repo: str,
        ref: str,
    ) -> List[Dict[str, Any]]:
        """Fetch deployment statuses for a git ref via the GitHub Deployments API."""
        deployments: List[Dict[str, Any]] = []
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                dep_url = f"{API_BASE}/repos/{owner}/{repo}/deployments?ref={ref}&per_page=50"
                r = await c.get(dep_url, headers=_headers(token))
                if r.status_code != 200:
                    logger.warning(
                        "get_deployment_events: %s/%s ref=%s HTTP %s",
                        owner,
                        repo,
                        ref,
                        r.status_code,
                    )
                    return []

                for dep in r.json():
                    dep_id = dep.get("id")
                    status_url = f"{API_BASE}/repos/{owner}/{repo}/deployments/{dep_id}/statuses?per_page=1"
                    sr = await c.get(status_url, headers=_headers(token))
                    latest_state = "unknown"
                    updated_at = dep.get("created_at", "")
                    if sr.status_code == 200:
                        statuses = sr.json()
                        if statuses:
                            latest_state = statuses[0].get("state", "unknown")
                            updated_at = statuses[0].get("updated_at", updated_at)

                    deployments.append(
                        {
                            "environment": dep.get("environment", "unknown"),
                            "state": latest_state,
                            "created_at": dep.get("created_at", ""),
                            "updated_at": updated_at,
                            "creator": (dep.get("creator") or {}).get("login"),
                            "description": dep.get("description"),
                        }
                    )
        except Exception as exc:
            logger.warning("get_deployment_events: %s/%s ref=%s error: %s", owner, repo, ref, exc)
        return deployments

    async def get_file_blame(
        self,
        token: str,
        owner: str,
        repo: str,
        path: str,
        ref: str = "HEAD",
    ) -> Dict[str, Any]:
        """Fetch blame via GitHub GraphQL API for code-survival analysis."""
        query = """
        query($owner: String!, $repo: String!, $expression: String!) {
          repository(owner: $owner, name: $repo) {
            object(expression: $expression) {
              ... on Blob {
                blame {
                  ranges {
                    startingLine
                    endingLine
                    commit {
                      oid
                      author { name date }
                    }
                  }
                }
              }
            }
          }
        }
        """
        variables = {
            "owner": owner,
            "repo": repo,
            "expression": f"{ref}:{path}",
        }
        result: Dict[str, Any] = {"file_path": path, "ref": ref, "ranges": []}
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(
                    "https://api.github.com/graphql",
                    headers=_headers(token),
                    json={"query": query, "variables": variables},
                )
                if r.status_code != 200:
                    logger.warning("get_file_blame: %s/%s GraphQL HTTP %s", owner, repo, r.status_code)
                    return result

                data = r.json()
                blame_obj = (data.get("data") or {}).get("repository", {}).get("object") or {}
                blame_data = blame_obj.get("blame") or {}
                for rng in blame_data.get("ranges", []):
                    commit = rng.get("commit") or {}
                    author_info = commit.get("author") or {}
                    result["ranges"].append(
                        {
                            "start_line": rng.get("startingLine"),
                            "end_line": rng.get("endingLine"),
                            "commit_sha": commit.get("oid", ""),
                            "author": author_info.get("name", ""),
                            "date": author_info.get("date", ""),
                        }
                    )
        except Exception as exc:
            logger.warning("get_file_blame: %s/%s %s@%s error: %s", owner, repo, path, ref, exc)
        return result

    async def handle_security_alert(
        self,
        webhook_payload: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Normalise GitHub security alert webhooks."""
        action = webhook_payload.get("action", "")
        alert: Optional[Dict[str, Any]] = None

        if "code_scanning_alert" in webhook_payload:
            raw = webhook_payload["code_scanning_alert"]
            instance = raw.get("most_recent_instance") or {}
            location = instance.get("location") or {}
            alert = {
                "alert_type": "code_scanning",
                "severity": (raw.get("rule") or {}).get("severity", "medium"),
                "file_path": location.get("path"),
                "rule_id": (raw.get("rule") or {}).get("id", "unknown"),
                "description": (raw.get("rule") or {}).get("description", ""),
                "created_at": raw.get("created_at", ""),
                "state": "open" if action in ("created", "reopened") else "fixed" if action == "fixed" else "dismissed",
            }
        elif "dependabot_alert" in webhook_payload or "alert" in webhook_payload:
            raw = webhook_payload.get("dependabot_alert") or webhook_payload.get("alert") or {}
            advisory = raw.get("security_advisory") or raw.get("security_vulnerability") or {}
            alert = {
                "alert_type": "dependabot",
                "severity": advisory.get("severity", "medium"),
                "file_path": (raw.get("dependency") or {}).get("manifest_path"),
                "rule_id": advisory.get("cve_id") or advisory.get("ghsa_id", "unknown"),
                "description": advisory.get("summary", ""),
                "created_at": raw.get("created_at", ""),
                "state": "open" if action in ("created", "reopened") else "fixed" if action == "fixed" else "dismissed",
            }
        elif "secret_scanning_alert" in webhook_payload:
            raw = webhook_payload["secret_scanning_alert"]
            alert = {
                "alert_type": "secret_scanning",
                "severity": "high",
                "file_path": None,
                "rule_id": raw.get("secret_type", "unknown"),
                "description": f"Secret detected: {raw.get('secret_type', 'unknown')}",
                "created_at": raw.get("created_at", ""),
                "state": "open"
                if action in ("created", "reopened")
                else "fixed"
                if action == "resolved"
                else "dismissed",
            }

        return alert

    async def create_pr_review(
        self,
        token: str,
        owner: str,
        repo: str,
        pr_number: int,
        body: str,
        event: str,
        comments: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Submit a PR review via the GitHub Reviews API.

        Fallback chain (each step tried only when the previous fails):
        1. Original event (e.g. REQUEST_CHANGES) + inline comments.
        2. If 422 own-PR error -> COMMENT + inline comments.
        3. Drop inline comments, keep the verdict (preserves REQUEST_CHANGES
           when only the inline comments were invalid — the common case).
        4. Downgrade to COMMENT body-only.
        """
        gh_event = self._REVIEW_EVENT_MAP.get(event, "COMMENT")

        gh_comments = []
        for c in comments or []:
            gc: Dict[str, Any] = {
                "path": c["path"],
                "line": c["line"],
                "body": c["body"],
                "side": c.get("side", "RIGHT"),
            }
            if c.get("start_line") is not None:
                gc["start_line"] = c["start_line"]
                gc["start_side"] = c.get("start_side", gc["side"])
            gh_comments.append(gc)

        payload: Dict[str, Any] = {"body": body, "event": gh_event}
        if gh_comments:
            payload["comments"] = gh_comments

        url = f"{API_BASE}/repos/{owner}/{repo}/pulls/{pr_number}/reviews"

        async def _post(p: Dict[str, Any]) -> httpx.Response:
            async with httpx.AsyncClient(timeout=30) as c:
                return await c.post(url, headers=_headers(token), json=p)

        def _ok(r: httpx.Response, **extra) -> Dict[str, Any]:
            data = r.json()
            result = {
                "ok": True,
                "review_id": data.get("id"),
                "state": data.get("state"),
                "html_url": data.get("html_url", ""),
            }
            result.update(extra)
            return result

        def _log_422(stage: str, response: httpx.Response) -> None:
            snippet = (response.text or "")[:500]
            logger.warning(
                "GitHub PR review stage=%s rejected for %s/%s #%s (HTTP %s): %s",
                stage,
                owner,
                repo,
                pr_number,
                response.status_code,
                snippet,
            )

        try:
            r = await _post(payload)
            if r.status_code in (200, 201):
                return _ok(r)

            _log_422("full", r)

            if r.status_code == 422 and gh_event == "REQUEST_CHANGES":
                body_json: Dict[str, Any] = {}
                try:
                    body_json = r.json()
                except Exception:
                    pass
                if self._is_own_pr_error(body_json):
                    logger.warning(
                        "GitHub rejected REQUEST_CHANGES for %s/%s #%s "
                        "(token owner is PR author). Downgrading to COMMENT.",
                        owner,
                        repo,
                        pr_number,
                    )
                    payload["event"] = "COMMENT"
                    r = await _post(payload)
                    if r.status_code in (200, 201):
                        return _ok(r, event_downgraded="REQUEST_CHANGES→COMMENT")
                    _log_422("own_pr_downgrade", r)

            # Keep the original verdict (REQUEST_CHANGES/APPROVE) but drop the
            # inline comments — most 422s are caused by a single inline comment
            # referencing a line outside the PR diff, and we must not silently
            # swallow the reviewer's verdict when the body is otherwise valid.
            if payload.get("comments"):
                payload_no_comments = {k: v for k, v in payload.items() if k != "comments"}
                logger.warning(
                    "PR review event=%s with inline comments failed for %s/%s #%s. "
                    "Retrying with event=%s and no inline comments.",
                    payload.get("event"),
                    owner,
                    repo,
                    pr_number,
                    payload.get("event"),
                )
                r = await _post(payload_no_comments)
                if r.status_code in (200, 201):
                    return _ok(
                        r,
                        inline_comments_dropped=True,
                    )
                _log_422("no_comments_same_event", r)
                payload = payload_no_comments

            # Final step: downgrade verdict to COMMENT (body-only).
            if payload.get("event") != "COMMENT":
                logger.warning(
                    "PR review event=%s still failing for %s/%s #%s. Downgrading to COMMENT body-only.",
                    payload.get("event"),
                    owner,
                    repo,
                    pr_number,
                )
                payload["event"] = "COMMENT"
                r = await _post(payload)
                if r.status_code in (200, 201):
                    return _ok(
                        r,
                        event_downgraded=f"{gh_event}→COMMENT",
                        inline_comments_dropped=bool(gh_comments),
                    )
                _log_422("comment_body_only", r)

            return {
                "ok": False,
                "status_code": r.status_code,
                "error": r.text[:500],
            }

        except Exception as exc:
            logger.exception(
                "Unexpected error posting PR review for %s/%s #%s",
                owner,
                repo,
                pr_number,
            )
            return {"ok": False, "error": str(exc)}

    # ── Advisory verification commit status ─────────────────────────────

    async def post_advisory_status(
        self,
        *,
        org_id: int,
        repo_full_name: str,
        sha: str,
        state: str,
        context: str = "cognitivtrust/advisory-verify",
        description: str = "",
        target_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Post a GitHub commit status check for advisory verification.

        Resolves the installation token via the existing token manager and
        POSTs to ``/repos/{owner}/{repo}/statuses/{sha}``. Best-effort: a
        missing installation, a 4xx, or any network error is logged and
        swallowed so the webhook handler keeps the rest of the pipeline
        intact. ``state`` must be one of GitHub's accepted values:
        ``error | failure | pending | success``. We map our internal
        ``neutral`` (used for advisory-only) to ``pending`` because the
        Statuses API does not accept ``neutral`` (Check Runs do, but the
        Statuses API is what the GitHub UI shows on the PR row).
        """
        normalised_state = {
            "neutral": "pending",
            "pending": "pending",
            "success": "success",
            "failure": "failure",
            "error": "error",
        }.get(state, "pending")

        token_manager = _get_token_manager()
        if token_manager is None:
            logger.debug("post_advisory_status: github token manager not configured")
            return {"ok": False, "error": "github_app_not_configured"}

        installations = self._get_active_installations(org_id)
        installation_id = self._resolve_installation_for_repo(
            org_id,
            repo_full_name,
            installations,
        )
        if not installation_id:
            logger.debug(
                "post_advisory_status: no installation for repo=%s org=%s",
                repo_full_name,
                org_id,
            )
            return {"ok": False, "error": "no_installation_for_repo"}

        try:
            token = await token_manager.get_installation_token(installation_id)
        except Exception as exc:
            logger.debug("post_advisory_status: token mint failed: %s", exc, exc_info=True)
            return {"ok": False, "error": "token_failed"}

        owner, repo = repo_full_name.split("/", 1) if "/" in repo_full_name else (repo_full_name, "")
        url = f"{API_BASE}/repos/{owner}/{repo}/statuses/{sha}"
        payload = {
            "state": normalised_state,
            "context": context,
            "description": description[:140] if description else "",
        }
        if target_url:
            payload["target_url"] = target_url

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(url, headers=_headers(token), json=payload)
        except Exception as exc:
            logger.debug("post_advisory_status: HTTP failed: %s", exc, exc_info=True)
            return {"ok": False, "error": "http_failed"}

        if response.status_code in (200, 201):
            return {"ok": True, "state": normalised_state, "context": context}
        logger.warning(
            "post_advisory_status: GitHub %s/%s %s -> HTTP %s: %s",
            owner,
            repo,
            sha[:8],
            response.status_code,
            response.text[:200],
        )
        return {
            "ok": False,
            "status_code": response.status_code,
            "error": response.text[:200],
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
        """Resolve a branch/tag name to its commit SHA.

        Returns *ref* unchanged if it already looks like a full SHA or if the
        API call fails.
        """
        if len(ref) == 40 and all(c in "0123456789abcdefABCDEF" for c in ref):
            return ref
        try:
            # Encode the ref into the URL path (keep '/' so 'feature/x' stays a
            # valid heads path) to avoid path injection / broken URLs.
            url = f"{API_BASE}/repos/{owner}/{repo}/git/ref/heads/{quote(ref, safe='/')}"
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(url, headers=_headers(token))
                if r.status_code == 200:
                    return r.json().get("object", {}).get("sha", ref)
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
        """Fetch the full file tree for a repo using the GitHub Git Trees API.

        Returns:
            List of ``{"path": ..., "type": ..., "sha": ..., "size": ...}`` dicts.
            Returns an empty list on API failure.
        """
        try:
            url = f"{API_BASE}/repos/{owner}/{repo}/git/trees/{quote(ref, safe='/')}"
            params = {"recursive": "1"} if recursive else {}
            async with httpx.AsyncClient(timeout=60) as c:
                r = await c.get(url, headers=_headers(token), params=params)
            if r.status_code != 200:
                logger.warning("get_repository_tree: %s/%s HTTP %s", owner, repo, r.status_code)
                return []
            data = r.json()
            if data.get("truncated"):
                logger.warning("get_repository_tree: %s/%s tree truncated by GitHub", owner, repo)
            return [
                {
                    "path": entry.get("path", ""),
                    "type": entry.get("type", "blob"),
                    "sha": entry.get("sha", ""),
                    "size": entry.get("size") or 0,
                }
                for entry in data.get("tree", [])
            ]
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
        """Fetch and decode a single file's content via the GitHub Contents API.

        Returns:
            ``{"path": ..., "content": ..., "encoding": "utf-8", "sha": ..., "size": ...}``

        Raises:
            FileNotFoundError: On HTTP 404.
            RuntimeError: On other non-200 responses.
        """
        import base64 as _base64

        url = f"{API_BASE}/repos/{owner}/{repo}/contents/{path}"
        async with httpx.AsyncClient(timeout=30) as c:
            r = await c.get(url, headers=_headers(token), params={"ref": ref})
        if r.status_code == 404:
            raise FileNotFoundError(f"File not found: {owner}/{repo}/{path}@{ref}")
        if r.status_code != 200:
            raise RuntimeError(f"get_file_content: {owner}/{repo}/{path} HTTP {r.status_code}")
        data = r.json()
        raw_content = data.get("content", "")
        encoding = data.get("encoding", "base64")
        if encoding == "base64":
            content = _base64.b64decode(raw_content.replace("\n", "")).decode("utf-8", errors="replace")
        else:
            content = raw_content
        return {
            "path": path,
            "content": content,
            "encoding": "utf-8",
            "sha": data.get("sha", ""),
            "size": data.get("size", len(content)),
        }

    async def get_files_batch(
        self,
        token: str,
        owner: str,
        repo: str,
        paths: List[str],
        ref: str = "HEAD",
    ) -> List[Dict[str, Any]]:
        """Fetch multiple files concurrently.

        Files that return 404 or raise an exception are silently skipped.

        Returns:
            List of file dicts (same shape as ``get_file_content``).
        """
        import asyncio as _asyncio

        async def _fetch(path: str) -> Optional[Dict[str, Any]]:
            try:
                return await self.get_file_content(token, owner, repo, path, ref=ref)
            except FileNotFoundError:
                logger.debug("get_files_batch: %s/%s/%s not found", owner, repo, path)
                return None
            except Exception as exc:
                logger.warning("get_files_batch: %s/%s/%s error: %s", owner, repo, path, exc)
                return None

        results = await _asyncio.gather(*[_fetch(p) for p in paths])
        return [r for r in results if r is not None]


plugin = GitHubPlugin()
