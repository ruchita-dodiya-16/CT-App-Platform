"""GitHub API-based apply path — no local .git clone required.

``GitHubAPIApplier`` creates branches, commits file changes, opens Pull Requests,
and enables auto-merge entirely through the GitHub REST/GraphQL API.  This is the
apply path used when the source was read via VFS (zero-clone) and no local
repository is available.

Requires a configured ``GitHubClient`` with sufficient write permissions
(``repo`` scope or a GitHub App installation token with contents + pull_requests).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from project_analysis.Auto.apply_idempotency import resolve_tier1_apply_target
from project_analysis.Auto.branch_naming import compute_patch_hash
from project_analysis.Auto.pr_metadata import build_autofix_metadata_block

if TYPE_CHECKING:
    from project_analysis.Auto.github.client import GitHubClient

logger = logging.getLogger(__name__)


class GitHubAPIApplier:
    """Apply patches and open PRs via the GitHub Contents + Refs API.

    Uses ``GitHubClient`` methods that call the GitHub REST API without requiring
    a local git repository.
    """

    def __init__(self, github_client: GitHubClient) -> None:
        self._client = github_client

    # ------------------------------------------------------------------
    # High-level entry point
    # ------------------------------------------------------------------

    def commit_file_to_branch(
        self,
        *,
        branch_name: str,
        repo_relative_path: str,
        file_content: str,
        message: str,
    ) -> dict[str, Any]:
        """Create *branch_name* (if needed) and commit *file_content* via Contents API."""
        client = self._client
        base_branch = getattr(client, "base_branch", "main") or "main"

        base_sha = client.get_branch_head_sha(base_branch)
        if not base_sha:
            return {"apply_status": "api_commit_failed", "reason": "could_not_resolve_base_sha"}

        client.create_branch_from_sha(new_branch=branch_name, sha=base_sha)

        _existing_content, blob_sha = client.get_file_meta(repo_relative_path, ref=branch_name)
        if not blob_sha:
            _existing_content, blob_sha = client.get_file_meta(repo_relative_path, ref=base_branch)

        put_ok = client.put_file(
            path=repo_relative_path,
            message=message,
            content=file_content,
            branch=branch_name,
            sha=blob_sha or "",
        )
        if not put_ok:
            return {"apply_status": "api_commit_failed", "reason": "put_file_failed"}

        return {
            "apply_status": "api_committed",
            "branch": branch_name,
            "repo_relative_path": repo_relative_path,
            "apply_path": "github_api",
        }

    def apply_and_open_pr(
        self,
        *,
        branch_name: str,
        file_path: Path,
        finding: dict[str, Any],
        validation: Any,
        confidence: float,
        finding_id: str,
        auto_merge: bool = False,
        file_content: str | None = None,
        repo_relative_path: str | None = None,
        run_id: str | None = None,
        diff: str | None = None,
    ) -> dict[str, Any]:
        """Apply a patch and open a PR entirely via the GitHub API.

        Returns a metadata dict compatible with the engine's apply result format.
        """
        client = self._client
        base_branch = getattr(client, "base_branch", "main") or "main"

        patch_diff = diff or ""
        patch_hash = compute_patch_hash(patch_diff) if patch_diff.strip() else ""

        resolution = resolve_tier1_apply_target(
            client,
            run_id=run_id,
            finding_id=finding_id,
            diff=patch_diff,
            base_branch=base_branch,
        )
        apply_status = str(resolution.get("apply_status") or "")

        if apply_status in {"already_exists_reusable", "already_exists_mismatch"}:
            resolution.setdefault("apply_path", "github_api")
            resolution.setdefault("patch_hash", patch_hash)
            return resolution

        target_branch = str(resolution.get("recommended_branch") or resolution.get("branch") or branch_name)
        if apply_status == "branch_exists_no_pr":
            target_branch = str(resolution.get("recommended_branch") or target_branch)

        if file_content is None:
            try:
                file_content = file_path.read_text(encoding="utf-8", errors="replace")
            except Exception as exc:
                return {"apply_status": "api_apply_failed", "reason": f"read_file:{exc}"}

        repo_rel = repo_relative_path or self._resolve_repo_relative(file_path)
        commit_message = f"fix(security): {str(finding.get('title', 'autofix')).strip()}"
        commit_meta = self.commit_file_to_branch(
            branch_name=target_branch,
            repo_relative_path=repo_rel,
            file_content=file_content,
            message=commit_message,
        )
        if commit_meta.get("apply_status") != "api_committed":
            return {
                "apply_status": "api_apply_failed",
                "reason": commit_meta.get("reason", "commit_failed"),
            }

        title = f"AutoFix: {str(finding.get('title', 'Security fix'))}"
        body = self._build_pr_body(
            finding,
            validation,
            confidence,
            job_id=str(run_id or ""),
            finding_id=finding_id,
            patch_hash=patch_hash or compute_patch_hash(patch_diff),
        )

        try:
            pr_info = client.create_or_get_pr(
                head=target_branch,
                base=base_branch,
                title=title,
                body=body,
            )
        except Exception as exc:
            return {"apply_status": "api_apply_failed", "reason": f"create_pr:{exc}"}

        git_meta: dict[str, Any] = {
            "apply_status": "api_applied_pr_opened",
            "branch": target_branch,
            "pr_url": pr_info.url,
            "pr_number": pr_info.number,
            "head_sha": pr_info.head_sha or "",
            "apply_path": "github_api",
            "patch_hash": patch_hash or compute_patch_hash(patch_diff),
            "can_auto_merge_existing": False,
        }

        # Immediate squash merge when auto_merge is enabled (engine may also merge).
        if auto_merge and pr_info.number:
            merge_status = self._try_merge_pr(pr_info.number)
            git_meta["merge_status"] = merge_status
            if merge_status == "merged":
                git_meta["final_tier"] = "TIER_1"

        return git_meta

    # ------------------------------------------------------------------
    # Auto-merge
    # ------------------------------------------------------------------

    def _try_merge_pr(self, pr_number: int) -> str:
        """Attempt an immediate squash merge via REST API."""
        try:
            merge_result = self._client.merge_pr(pr_number, merge_method="squash")
            if isinstance(merge_result, dict):
                if merge_result.get("merged"):
                    return "merged"
                return str(merge_result.get("merge_status") or "failed")
        except Exception as exc:
            logger.debug("_try_merge_pr failed pr=%d: %s", pr_number, exc)
        return "merge_failed"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_repo_relative(file_path: Path) -> str:
        """Return the repo-relative path for *file_path*.

        Strips common workspace prefix segments, falling back to the file name.
        """
        try:
            from project_analysis.Auto.vfs_source_materializer import parse_repo_qualified_path

            parsed = parse_repo_qualified_path(file_path.as_posix())
            if parsed is not None:
                return parsed[1]
            if not file_path.is_absolute():
                return file_path.as_posix()
            parts = file_path.parts
            for i, part in enumerate(parts):
                if part in ("src", "app", "backend", "frontend", "lib", "pkg"):
                    return "/".join(parts[i:])
            return file_path.name
        except Exception:
            return file_path.name

    @staticmethod
    def _build_pr_body(
        finding: dict[str, Any],
        validation: Any,
        confidence: float,
        *,
        job_id: str = "",
        finding_id: str = "",
        patch_hash: str = "",
    ) -> str:
        meta_block = ""
        if job_id and finding_id and patch_hash:
            meta_block = build_autofix_metadata_block(
                job_id=job_id,
                finding_id=finding_id,
                patch_hash=patch_hash,
                tier_candidate="TIER_1",
            )
        lines = [
            meta_block,
            "## AutoFix — Security Patch",
            "",
            f"**Finding:** {finding.get('title', '')}",
            f"**Severity:** {finding.get('severity', 'unknown')}",
            "",
            "### Description",
            finding.get("threat_description") or finding.get("description") or "_No description_",
            "",
            "### Fix",
            finding.get("fix") or "_See diff_",
            "",
            f"**Confidence:** {confidence:.0%}",
            "",
            "> _Opened by CognitivTrust AutoFix via GitHub API (VFS/no-clone path)_",
        ]
        return "\n".join(line for line in lines if line is not None)
