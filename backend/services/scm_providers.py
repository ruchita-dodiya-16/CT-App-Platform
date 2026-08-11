"""
SCM provider abstraction for repository onboarding, branch discovery, and cloning.

Each provider encapsulates its own clone-URL construction, git auth environment,
and token validation/refresh logic so callers never branch on provider name.
"""

import base64
import logging
import re
from abc import ABC, abstractmethod
from typing import Any, Callable, Dict, List, Mapping, Optional

from fastapi import HTTPException

from services.azuredevops_service import AzureDevOpsService
from services.github_service import GitHubService

logger = logging.getLogger(__name__)


class SCMProvider(ABC):
    """Abstract provider contract for SCM repository operations."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Canonical provider key, e.g. 'github' or 'azure_devops'."""
        ...

    @abstractmethod
    async def list_available_repositories(
        self,
        token: str,
        query_params: Mapping[str, str],
    ) -> List[Dict[str, Any]]:
        """Return provider repositories available for onboarding."""
        ...

    @abstractmethod
    async def list_repository_branches(
        self,
        token: str,
        repository: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        """Return branch list for an onboarded repository."""
        ...

    @abstractmethod
    def normalize_repository_payload(
        self,
        provider_repo: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Normalize provider repo payload to RepositoryService args."""
        ...

    # ------------------------------------------------------------------ #
    #  Cloning support — subclasses provide provider-specific details     #
    # ------------------------------------------------------------------ #

    @abstractmethod
    def get_clone_url(self, repo: Dict[str, Any]) -> str:
        """Return the HTTPS clone URL for *repo*."""
        ...

    @abstractmethod
    def build_git_auth_env(self, token: Optional[str]) -> Dict[str, str]:
        """Return env-var dict that authenticates `git clone` for this provider."""
        ...

    # ------------------------------------------------------------------ #
    #  Centralized token validation + refresh                            #
    # ------------------------------------------------------------------ #

    async def ensure_valid_token(
        self,
        token: str,
        user_id: int,
        *,
        _get_fresh: Optional[Callable] = None,
    ) -> str:
        """Validate *token* against the provider; if expired/revoked, refresh.

        *_get_fresh* should be ``AuthService.get_user_token_fresh`` or an
        equivalent coroutine ``(user_id, provider, *, force_refresh) -> dict``.
        Returns a usable access token (possibly refreshed).  The refreshed
        token is persisted to the database by *_get_fresh* so future calls
        use the new token automatically.
        """
        ok = await self._quick_token_check(token)
        if ok:
            return token

        if _get_fresh is None:
            raise RuntimeError(f"{self.provider_name} token is invalid/expired and no refresh callback was provided.")

        logger.info("Token invalid for %s; force-refreshing for user %s", self.provider_name, user_id)

        # force_refresh=True ensures refresh happens even if the stored
        # expires_at has not passed (handles server-side revocation).
        refreshed = await _get_fresh(
            user_id,
            self.provider_name,
            force_refresh=True,
        )
        new_token = (refreshed or {}).get("access_token")
        if new_token and new_token != token:
            logger.info("Token refreshed and persisted for %s user %s", self.provider_name, user_id)
            return new_token

        raise RuntimeError(
            f"{self.provider_name} token expired and refresh failed. Please reconnect in Organization Settings."
        )

    async def _quick_token_check(self, token: str) -> bool:
        """Fast liveness check — override per provider."""
        return True


class GitHubSCMProvider(SCMProvider):
    @property
    def provider_name(self) -> str:
        return "github"

    async def list_available_repositories(
        self,
        token: str,
        query_params: Mapping[str, str],
    ) -> List[Dict[str, Any]]:
        return await GitHubService.list_user_repos(token)

    async def list_repository_branches(
        self,
        token: str,
        repository: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        owner = repository.get("owner", "")
        name = repository.get("name", "")
        if not owner or not name:
            raise HTTPException(
                status_code=400,
                detail="GitHub repository owner/name missing for branch lookup",
            )
        return await GitHubService.list_repo_branches(owner, name, token)

    def normalize_repository_payload(
        self,
        provider_repo: Dict[str, Any],
    ) -> Dict[str, Any]:
        owner_data = provider_repo.get("owner") or {}
        owner = owner_data.get("login") if isinstance(owner_data, dict) else ""
        visibility = "private" if provider_repo.get("private") is True else "public"
        return {
            "external_id": str(provider_repo.get("id") or ""),
            "owner": owner or "",
            "name": provider_repo.get("name") or "",
            "visibility": visibility,
            "default_branch": provider_repo.get("default_branch") or "main",
            "repo_data": provider_repo,
        }

    # -- Cloning support --------------------------------------------------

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

    async def _quick_token_check(self, token: str) -> bool:
        result = await GitHubService.verify_token(token)
        return result.get("ok", False) if isinstance(result, dict) else False


class AzureDevOpsSCMProvider(SCMProvider):
    @property
    def provider_name(self) -> str:
        return "azure_devops"

    async def list_available_repositories(
        self,
        token: str,
        query_params: Mapping[str, str],
    ) -> List[Dict[str, Any]]:
        organization = (query_params.get("organization") or "").strip()
        project = (query_params.get("project") or "").strip()

        if organization and project:
            repos = await AzureDevOpsService.list_repositories(token, organization, project)
            for repo in repos:
                repo["organization"] = organization
                repo["project_name"] = project
            return repos

        # Fallback: flatten repos across all visible orgs/projects
        max_orgs = int(query_params.get("max_orgs") or 5)
        max_projects = int(query_params.get("max_projects_per_org") or 20)
        flattened: List[Dict[str, Any]] = []

        orgs = await AzureDevOpsService.list_organizations(token)
        for org in orgs[:max_orgs]:
            org_name = (org or {}).get("name")
            if not org_name:
                continue
            try:
                projects = await AzureDevOpsService.list_projects(token, org_name)
            except Exception:
                continue
            for proj in projects[:max_projects]:
                project_name = (proj or {}).get("name")
                if not project_name:
                    continue
                try:
                    repos = await AzureDevOpsService.list_repositories(token, org_name, project_name)
                except Exception:
                    continue
                for repo in repos:
                    repo["organization"] = org_name
                    repo["project_name"] = project_name
                    flattened.append(repo)

        return flattened

    async def list_repository_branches(
        self,
        token: str,
        repository: Dict[str, Any],
    ) -> List[Dict[str, Any]]:
        repo_data = repository.get("repo_data") or {}
        project_data = repo_data.get("project") if isinstance(repo_data.get("project"), dict) else {}
        raw_project = repo_data.get("project")
        raw_project_name = (
            raw_project.get("name")
            if isinstance(raw_project, dict)
            else (raw_project if isinstance(raw_project, str) else None)
        )

        organization = (
            repo_data.get("organization") or repo_data.get("owner") or repository.get("owner") or ""
        ).strip() or None
        project = (repo_data.get("project_name") or raw_project_name or project_data.get("name") or "").strip() or None

        # Fallback: try extracting from remote_url or clone_url
        # Format: https://dev.azure.com/{org}/{project}/_git/{repo}
        if not organization or not project:
            clone_url = repo_data.get("clone_url") or repo_data.get("remote_url") or repo_data.get("url") or ""
            m = re.match(
                r"https?://dev\.azure\.com/([^/]+)/([^/]+)/_git/",
                clone_url,
            )
            if m:
                organization = organization or m.group(1)
                project = project or m.group(2)

        repo_id = repository.get("external_id") or str(repo_data.get("id") or "") or repository.get("name")

        missing = []
        if not organization:
            missing.append("organization")
        if not project:
            missing.append("project")
        if not repo_id:
            missing.append("external_id")

        if missing:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Azure DevOps repository metadata incomplete — "
                    f"missing: {', '.join(missing)}. "
                    f"repo_data keys: {sorted(repo_data.keys()) if repo_data else '(empty)'}. "
                    f"Try re-onboarding this repository."
                ),
            )

        return await AzureDevOpsService.list_repo_branches(
            token=token,
            organization=organization,
            project=project,
            repo_id=str(repo_id),
        )

    def normalize_repository_payload(
        self,
        provider_repo: Dict[str, Any],
    ) -> Dict[str, Any]:
        raw_project = provider_repo.get("project")
        project_data = raw_project if isinstance(raw_project, dict) else {}
        raw_project_name = raw_project.get("name") if isinstance(raw_project, dict) else raw_project
        organization = provider_repo.get("organization") or provider_repo.get("owner") or ""
        project_name = provider_repo.get("project_name") or raw_project_name or project_data.get("name") or ""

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
            "owner": organization or project_name or "azure-devops",
            "name": provider_repo.get("name") or "",
            "visibility": "private",
            "default_branch": provider_repo.get("default_branch") or "main",
            "repo_data": repo_data,
        }

    # -- Cloning support --------------------------------------------------

    def get_clone_url(self, repo: Dict[str, Any]) -> str:
        from urllib.parse import quote

        provider_meta = repo.get("provider_meta") or repo.get("metadata", {})
        url = (
            provider_meta.get("clone_url")
            or provider_meta.get("remote_url")
            or provider_meta.get("url")
            or repo.get("clone_url")
        )
        if url:
            return str(url)
        organization = provider_meta.get("organization") or repo.get("organization")
        project = provider_meta.get("project") or repo.get("project")
        repo_name = repo.get("name") or (repo.get("full_name", "") or "").split("/")[-1]
        if not organization or not project or not repo_name:
            raise ValueError("Azure DevOps clone requires organization/project/repo name metadata")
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

    async def _quick_token_check(self, token: str) -> bool:
        result = await AzureDevOpsService.verify_token(token)
        return result.get("ok", False) if isinstance(result, dict) else False


_SCM_PROVIDERS: Dict[str, SCMProvider] = {
    "github": GitHubSCMProvider(),
    "azure_devops": AzureDevOpsSCMProvider(),
}


def get_scm_provider(provider: str) -> SCMProvider:
    key = (provider or "").strip().lower()
    scm = _SCM_PROVIDERS.get(key)
    if not scm:
        available = ", ".join(sorted(_SCM_PROVIDERS.keys()))
        raise HTTPException(
            status_code=400,
            detail=(f"Provider '{provider}' not supported. Available providers: {available}"),
        )
    return scm
