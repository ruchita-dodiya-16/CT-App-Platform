"""
PR-specific GitHub operations for Pull Request Analysis.
Isolated from the shared GitHubService so PR diff fetching does not affect other services.
"""

from __future__ import annotations

import base64
from typing import Optional
from urllib.parse import quote

import httpx
from fastapi import HTTPException


async def fetch_pr_diff(
    owner: str,
    repo: str,
    pull_number: int,
    token: Optional[str] = None,
) -> str:
    """
    Fetch the raw git diff for a pull request.

    Args:
        owner: Repository owner (user or organization)
        repo: Repository name
        pull_number: Pull request number
        token: GitHub access token (required for private repos)

    Returns:
        Raw diff string (unified diff format)
    """
    headers = {"Accept": "application/vnd.github.diff"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pull_number}"
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.get(url, headers=headers)
    if r.status_code != 200:
        try:
            msg = r.json().get("message", r.text)
        except Exception:
            msg = r.text
        raise HTTPException(
            status_code=r.status_code,
            detail=msg or "Failed to fetch PR diff",
        )
    return r.text or ""


async def fetch_pr_head_files(
    owner: str,
    repo: str,
    pull_number: int,
    *,
    token: Optional[str] = None,
    head_sha: str | None = None,
    candidate_paths: list[str] | None = None,
    org_id: int | None = None,
) -> dict[str, str]:
    """Fetch decoded text content for selected PR head files.

    Uses VCSContentService for zero-clone file fetching when org_id is provided.
    Falls back to direct GitHub Contents API when org_id is not available.
    """
    if org_id is not None:
        from services.vcs_content_service import get_vcs_content_service

        service = get_vcs_content_service()
        session = await service.init_repo_session(org_id, owner, repo, ref=head_sha or "HEAD")
        paths = candidate_paths or [e["path"] for e in session.tree if e["type"] == "blob"]
        return await service.read_files_batch(session, paths)

    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    candidate_set = {path for path in (candidate_paths or []) if path}
    changed_paths: list[str] = []
    page = 1
    async with httpx.AsyncClient(timeout=60) as client:
        while True:
            url = f"https://api.github.com/repos/{owner}/{repo}/pulls/{pull_number}/files"
            r = await client.get(url, headers=headers, params={"per_page": 100, "page": page})
            if r.status_code != 200:
                try:
                    msg = r.json().get("message", r.text)
                except Exception:
                    msg = r.text
                raise HTTPException(
                    status_code=r.status_code,
                    detail=msg or "Failed to fetch PR file list",
                )
            payload = r.json()
            if not isinstance(payload, list) or not payload:
                break
            for entry in payload:
                if not isinstance(entry, dict):
                    continue
                path = str(entry.get("filename") or "")
                status = str(entry.get("status") or "")
                if not path or status == "removed":
                    continue
                if candidate_set and path not in candidate_set:
                    continue
                changed_paths.append(path)
            if len(payload) < 100:
                break
            page += 1

        results: dict[str, str] = {}
        for path in sorted(dict.fromkeys(changed_paths)):
            content_url = f"https://api.github.com/repos/{owner}/{repo}/contents/{quote(path, safe='/')}"
            params = {"ref": head_sha} if head_sha else None
            r = await client.get(content_url, headers=headers, params=params)
            if r.status_code != 200:
                continue
            payload = r.json()
            if not isinstance(payload, dict) or payload.get("type") != "file":
                continue
            content = payload.get("content")
            encoding = str(payload.get("encoding") or "")
            if not isinstance(content, str):
                continue
            try:
                if encoding == "base64":
                    decoded = base64.b64decode(content.encode("utf-8"), validate=False).decode(
                        "utf-8",
                        errors="replace",
                    )
                else:
                    decoded = content
            except Exception:
                continue
            results[path] = decoded
    return results
