"""
Azure DevOps Integration Service - Shared utilities for Azure DevOps API operations.

This service centralizes Azure DevOps-related functionality, mirroring the pattern
established by GitHubService for GitHub integration.  It is provider-specific;
generic "build analysis" logic lives in the CAA agent layer, not here.
"""

import re
from typing import Any, Dict, List, Optional

import httpx
from fastapi import Request


class AzureDevOpsService:
    """Service for Azure DevOps API operations."""

    ADO_API_VERSION = "7.1"

    # ------------------------------------------------------------------ #
    #  Token resolution (session -> header fallback, same as GitHub)      #
    # ------------------------------------------------------------------ #

    @staticmethod
    def get_token_from_request(request: Request) -> Optional[str]:
        """
        Get Azure DevOps token from request.
        Priority: session -> Authorization header -> X-AzureDevOps-Token header
        """
        # Session token
        session_token = request.session.get("ado_access_token") or request.session.get("azure_devops_access_token")
        if session_token:
            return session_token

        # Authorization header (bearer)
        auth_header = request.headers.get("Authorization")
        if auth_header:
            m = re.match(r"^\s*Bearer\s+(.+)$", auth_header.strip(), flags=re.IGNORECASE)
            if m:
                return m.group(1).strip()

        # Dedicated header
        x_hdr = request.headers.get("X-AzureDevOps-Token")
        if x_hdr and x_hdr.strip():
            return x_hdr.strip()

        return None

    # ------------------------------------------------------------------ #
    #  Token verification                                                 #
    # ------------------------------------------------------------------ #

    @staticmethod
    async def verify_token(token: Optional[str]) -> Dict[str, Any]:
        """
        Verify an Azure DevOps PAT or OAuth token.

        PATs use Basic auth with an empty username.
        OAuth tokens use Bearer auth.

        Returns:
            Dict with keys: ok, display_name, email, public_alias, error
        """
        if not token:
            return {
                "ok": False,
                "display_name": None,
                "email": None,
                "public_alias": None,
                "error": "missing",
            }

        # ADO PATs require Basic auth: base64(":token")
        # OAuth tokens use Bearer.  We try Bearer first, then fall back to
        # Basic (PAT) if Bearer returns 401/203.
        headers_options = [
            {"Authorization": f"Bearer {token}"},
            {"Authorization": "Basic " + __import__("base64").b64encode(f":{token}".encode()).decode()},
        ]

        profile_url = "https://app.vssps.visualstudio.com/_apis/profile/profiles/me?api-version=6.0"

        for headers in headers_options:
            try:
                async with httpx.AsyncClient(timeout=12, follow_redirects=False) as client:
                    r = await client.get(profile_url, headers=headers)

                if r.status_code == 200:
                    data = r.json()
                    return {
                        "ok": True,
                        "display_name": data.get("displayName"),
                        "email": data.get("emailAddress"),
                        "public_alias": data.get("publicAlias"),
                        "id": data.get("id"),
                        "error": None,
                    }
            except Exception:
                continue

        return {
            "ok": False,
            "display_name": None,
            "email": None,
            "public_alias": None,
            "error": "Invalid or expired Azure DevOps token",
        }

    # ------------------------------------------------------------------ #
    #  Organization / Project / Repository listing                        #
    # ------------------------------------------------------------------ #

    @staticmethod
    async def _ado_get(url: str, token: str, params: Optional[Dict[str, Any]] = None) -> Any:
        """Helper: authenticated GET against Azure DevOps REST APIs."""
        import base64

        headers_options = [
            {"Authorization": f"Bearer {token}", "Accept": "application/json"},
            {
                "Authorization": "Basic " + base64.b64encode(f":{token}".encode()).decode(),
                "Accept": "application/json",
            },
        ]

        last_status: Optional[int] = None
        last_error: Optional[Exception] = None
        for headers in headers_options:
            try:
                async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
                    r = await client.get(url, headers=headers, params=params)
                last_status = r.status_code
                if r.status_code == 200:
                    return r.json()
                # 401, 203, and 3xx redirects (302 to sign-in page) all
                # indicate an auth failure — try the next auth method.
                if r.status_code in (401, 203) or (300 <= r.status_code < 400):
                    continue
                r.raise_for_status()
            except Exception as exc:
                last_error = exc
                continue

        if last_status and (last_status in (401, 203) or 300 <= last_status < 400):
            raise RuntimeError(
                "Azure DevOps authentication failed — the token may be "
                "expired or revoked. Please reconnect your Azure DevOps "
                "account in Organization Settings."
            )

        raise last_error or RuntimeError("Azure DevOps request failed with all auth methods")

    @staticmethod
    async def list_organizations(token: str) -> List[Dict[str, Any]]:
        """
        List Azure DevOps organizations the user has access to.

        Uses the Accounts API via the member ID from the profile.
        """
        # First get the user's memberId from the profile
        who = await AzureDevOpsService.verify_token(token)
        if not who.get("ok"):
            raise RuntimeError(f"Token verification failed: {who.get('error')}")

        member_id = who.get("public_alias") or who.get("id")
        if not member_id:
            return []

        url = f"https://app.vssps.visualstudio.com/_apis/accounts?memberId={member_id}&api-version=6.0"
        data = await AzureDevOpsService._ado_get(url, token)
        orgs = data.get("value", []) if isinstance(data, dict) else []

        return [
            {
                "id": org.get("accountId"),
                "name": org.get("accountName"),
                "url": org.get("accountUri"),
            }
            for org in orgs
        ]

    @staticmethod
    async def list_projects(token: str, organization: str) -> List[Dict[str, Any]]:
        """List projects within an Azure DevOps organization."""
        url = f"https://dev.azure.com/{organization}/_apis/projects?api-version={AzureDevOpsService.ADO_API_VERSION}"
        data = await AzureDevOpsService._ado_get(url, token)
        projects = data.get("value", []) if isinstance(data, dict) else []

        return [
            {
                "id": p.get("id"),
                "name": p.get("name"),
                "description": p.get("description"),
                "state": p.get("state"),
                "url": p.get("url"),
            }
            for p in projects
        ]

    @staticmethod
    async def list_repositories(token: str, organization: str, project: str) -> List[Dict[str, Any]]:
        """List Git repositories in an Azure DevOps project."""
        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/git/repositories"
            f"?api-version={AzureDevOpsService.ADO_API_VERSION}"
        )
        data = await AzureDevOpsService._ado_get(url, token)
        repos = data.get("value", []) if isinstance(data, dict) else []

        return [
            {
                "id": r.get("id"),
                "name": r.get("name"),
                "default_branch": (r.get("defaultBranch") or "").replace("refs/heads/", ""),
                "remote_url": r.get("remoteUrl"),
                "url": r.get("webUrl"),
                "size": r.get("size"),
                "is_private": bool(r.get("isPrivate", True)),
                "project": {
                    "id": (r.get("project") or {}).get("id"),
                    "name": (r.get("project") or {}).get("name"),
                },
            }
            for r in repos
        ]

    @staticmethod
    async def list_repo_branches(
        token: str,
        organization: str,
        project: str,
        repo_id: str,
    ) -> List[Dict[str, Any]]:
        """List branches for a given Azure DevOps repository."""
        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/git/repositories/{repo_id}/refs"
            f"?filter=heads/&api-version={AzureDevOpsService.ADO_API_VERSION}"
        )
        data = await AzureDevOpsService._ado_get(url, token)
        refs = data.get("value", []) if isinstance(data, dict) else []
        branches = []
        for ref in refs:
            name = (ref.get("name") or "").replace("refs/heads/", "")
            if not name:
                continue
            branches.append(
                {
                    "name": name,
                    "protected": False,
                    "commit": {"sha": ref.get("objectId")},
                }
            )
        branches.sort(key=lambda x: x["name"])
        return branches

    @staticmethod
    async def list_pipelines(
        token: str,
        organization: str,
        project: str,
        top: int = 50,
    ) -> List[Dict[str, Any]]:
        """List Azure DevOps pipelines/definitions for a project."""
        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/build/definitions"
            f"?api-version={AzureDevOpsService.ADO_API_VERSION}&$top={top}"
        )
        data = await AzureDevOpsService._ado_get(url, token)
        definitions = data.get("value", []) if isinstance(data, dict) else []
        return [
            {
                "id": d.get("id"),
                "name": d.get("name"),
                "path": d.get("path"),
                "queue_status": d.get("queueStatus"),
                "url": d.get("url"),
            }
            for d in definitions
        ]

    # ------------------------------------------------------------------ #
    #  Build listing                                                      #
    # ------------------------------------------------------------------ #

    @staticmethod
    async def list_builds(
        token: str,
        organization: str,
        project: str,
        repo_id: Optional[str] = None,
        repo_name: Optional[str] = None,
        top: int = 20,
    ) -> List[Dict[str, Any]]:
        """List recent builds in an Azure DevOps project."""
        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/build/builds"
            f"?api-version={AzureDevOpsService.ADO_API_VERSION}"
            f"&$top={top}&queryOrder=finishTimeDescending"
        )
        # Prefer stable repository ID filtering. Fallback to name only if ID
        # was not supplied by the caller.
        if repo_id:
            url += f"&repositoryId={repo_id}&repositoryType=TfsGit"
        elif repo_name:
            url += f"&repositoryId={repo_name}&repositoryType=TfsGit"

        data = await AzureDevOpsService._ado_get(url, token)
        builds = data.get("value", []) if isinstance(data, dict) else []

        return [
            {
                "id": b.get("id"),
                "build_number": b.get("buildNumber"),
                "status": b.get("status"),
                "result": b.get("result"),
                "source_branch": (b.get("sourceBranch") or "").replace("refs/heads/", ""),
                "source_version": b.get("sourceVersion"),
                "start_time": b.get("startTime"),
                "finish_time": b.get("finishTime"),
                "definition": {
                    "id": (b.get("definition") or {}).get("id"),
                    "name": (b.get("definition") or {}).get("name"),
                },
                "requested_by": (b.get("requestedBy") or {}).get("displayName"),
                "url": (b.get("_links") or {}).get("web", {}).get("href"),
            }
            for b in builds
        ]

    @staticmethod
    async def get_build(
        token: str,
        organization: str,
        project: str,
        build_id: str,
    ) -> Dict[str, Any]:
        """Get build details for a specific build ID."""
        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/build/builds/{build_id}"
            f"?api-version={AzureDevOpsService.ADO_API_VERSION}"
        )
        b = await AzureDevOpsService._ado_get(url, token)
        if not isinstance(b, dict):
            raise RuntimeError(f"Unexpected build response type for build_id={build_id}")
        return {
            "id": b.get("id"),
            "build_number": b.get("buildNumber"),
            "status": b.get("status"),
            "result": b.get("result"),
            "reason": b.get("reason"),
            "source_branch": (b.get("sourceBranch") or "").replace("refs/heads/", ""),
            "source_version": b.get("sourceVersion"),
            "queue_time": b.get("queueTime"),
            "start_time": b.get("startTime"),
            "finish_time": b.get("finishTime"),
            "definition": {
                "id": (b.get("definition") or {}).get("id"),
                "name": (b.get("definition") or {}).get("name"),
            },
            "repository": {
                "id": (b.get("repository") or {}).get("id"),
                "name": (b.get("repository") or {}).get("name"),
                "type": (b.get("repository") or {}).get("type"),
            },
            "requested_by": (b.get("requestedBy") or {}).get("displayName"),
            "requested_for": (b.get("requestedFor") or {}).get("displayName"),
            "url": (b.get("_links") or {}).get("web", {}).get("href"),
        }

    @staticmethod
    async def get_build_timeline(
        token: str,
        organization: str,
        project: str,
        build_id: str,
    ) -> List[Dict[str, Any]]:
        """Get timeline records for a specific build execution."""
        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/build/builds/{build_id}/timeline"
            f"?api-version={AzureDevOpsService.ADO_API_VERSION}"
        )
        data = await AzureDevOpsService._ado_get(url, token)
        records = data.get("records", []) if isinstance(data, dict) else []
        return [
            {
                "id": r.get("id"),
                "parent_id": r.get("parentId"),
                "type": r.get("type"),
                "name": r.get("name"),
                "state": r.get("state"),
                "result": r.get("result"),
                "start_time": r.get("startTime"),
                "finish_time": r.get("finishTime"),
                "worker_name": r.get("workerName"),
                "log_url": (r.get("log") or {}).get("url"),
                "error_count": r.get("errorCount", 0),
                "warning_count": r.get("warningCount", 0),
            }
            for r in records
        ]

    # ------------------------------------------------------------------ #
    #  Source download (for CAA workspace staging)                         #
    # ------------------------------------------------------------------ #

    @staticmethod
    async def download_repo_archive(
        token: str,
        organization: str,
        project: str,
        repo_id: str,
        commit_sha: Optional[str] = None,
        branch: Optional[str] = None,
        dest_path: str = "",
    ) -> str:
        """
        Download a repository snapshot as a zip and extract to *dest_path*.

        Uses the Azure DevOps Items API to get a zip of the repo at the
        specified commit or branch HEAD.

        Returns:
            The path to the extracted codebase directory.
        """
        import base64
        import tempfile
        import zipfile
        from pathlib import Path

        version_descriptor = ""
        if commit_sha:
            version_descriptor = f"&versionDescriptor.version={commit_sha}&versionDescriptor.versionType=commit"
        elif branch:
            version_descriptor = f"&versionDescriptor.version={branch}&versionDescriptor.versionType=branch"

        url = (
            f"https://dev.azure.com/{organization}/{project}"
            f"/_apis/git/repositories/{repo_id}/items"
            f"?scopePath=/&download=true&$format=zip"
            f"&api-version={AzureDevOpsService.ADO_API_VERSION}"
            f"{version_descriptor}"
        )

        headers_options = [
            {"Authorization": f"Bearer {token}"},
            {"Authorization": "Basic " + base64.b64encode(f":{token}".encode()).decode()},
        ]

        dest = Path(dest_path)
        dest.mkdir(parents=True, exist_ok=True)

        for headers in headers_options:
            try:
                async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=30)) as client:
                    r = await client.get(url, headers=headers, follow_redirects=True)

                if r.status_code == 200:
                    # Write zip to a temp file and extract
                    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp:
                        tmp.write(r.content)
                        tmp_path = tmp.name

                    with zipfile.ZipFile(tmp_path, "r") as zf:
                        zf.extractall(dest)

                    Path(tmp_path).unlink(missing_ok=True)
                    return str(dest)

                if r.status_code in (401, 203):
                    continue
                r.raise_for_status()
            except Exception:
                continue

        raise RuntimeError("Failed to download repository archive from Azure DevOps")
