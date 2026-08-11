"""GitHub REST API helpers for integration routes."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx
from starlette.requests import Request


class GitHubService:
    _API = "https://api.github.com"

    @staticmethod
    def get_token_from_request(request: Request) -> Optional[str]:
        tok = request.session.get("gh_access_token")
        return tok.strip() if isinstance(tok, str) and tok.strip() else None

    @staticmethod
    async def verify_token(token: str) -> Dict[str, Any]:
        if not token:
            return {"ok": False, "error": "missing", "scopes": "", "login": None, "id": None}
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=20.0) as client:
            r = await client.get(f"{GitHubService._API}/user", headers=headers)
        if r.status_code != 200:
            return {
                "ok": False,
                "error": r.text[:200] or r.reason_phrase,
                "scopes": "",
                "login": None,
                "id": None,
            }
        data = r.json()
        scope_hdr = r.headers.get("X-OAuth-Scopes") or ""
        return {
            "ok": True,
            "login": data.get("login"),
            "id": data.get("id"),
            "scopes": scope_hdr,
            "error": None,
        }

    @staticmethod
    async def list_user_repos(token: str) -> List[Dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        out: List[Dict[str, Any]] = []
        url = f"{GitHubService._API}/user/repos?per_page=100"
        async with httpx.AsyncClient(timeout=30.0) as client:
            while url:
                r = await client.get(url, headers=headers)
                r.raise_for_status()
                for repo in r.json():
                    out.append(
                        {
                            "id": repo.get("id"),
                            "name": repo.get("name"),
                            "full_name": repo.get("full_name"),
                            "private": repo.get("private"),
                            "default_branch": repo.get("default_branch"),
                            "html_url": repo.get("html_url"),
                        }
                    )
                url = r.links.get("next", {}).get("url")
        return out

    @staticmethod
    async def list_repo_branches(owner: str, repo: str, token: str) -> List[Dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        url = f"{GitHubService._API}/repos/{owner}/{repo}/branches?per_page=100"
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(url, headers=headers)
            r.raise_for_status()
            raw = r.json()
        return [
            {
                "name": b.get("name"),
                "protected": b.get("protected"),
                "commit": (b.get("commit") or {}).get("sha"),
            }
            for b in raw
        ]

    @staticmethod
    async def list_repo_pulls(
        owner: str,
        repo: str,
        token: str,
        base: Optional[str] = None,
        state: str = "open",
    ) -> List[Dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        q = f"state={state}"
        if base:
            q += f"&base={quote(base, safe='')}"
        url = f"{GitHubService._API}/repos/{owner}/{repo}/pulls?{q}&per_page=100"
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.get(url, headers=headers)
            r.raise_for_status()
            raw = r.json()
        pulls = []
        for pr in raw:
            user = pr.get("user") or {}
            pulls.append(
                {
                    "number": pr.get("number"),
                    "title": pr.get("title"),
                    "state": pr.get("state"),
                    "author": user.get("login"),
                    "html_url": pr.get("html_url"),
                }
            )
        return pulls
