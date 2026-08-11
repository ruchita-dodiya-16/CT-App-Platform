"""Materialize AutoFix source files from the zero-clone VFS into project repos/.

Project analysis reads code via VCS API (VFS) without cloning repos to disk.
AutoFix still resolves finding locations under ``project_workspace/<id>/repos/``.
This module bridges the gap by fetching affected files from the registered VFS
context and writing them to the workspace layout AutoFix expects.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from project_analysis.workspace import repos_root

logger = logging.getLogger(__name__)

_CODEBASE_MARKER = "/codebase/"
_WORKSPACE_PATH_MARKERS = frozenset(
    {"organization_workspace", "project_workspace", "repos", "volumes", "tmp", "app"}
)


def parse_repo_qualified_path(file_hint: str) -> tuple[str, str] | None:
    """Parse repo-qualified file hints into ``(repo_full_name, inner_path)``.

    Supports:
      - ``owner/repo/codebase/src/auth.ts`` → (``owner/repo``, ``src/auth.ts``)
      - ``owner/repo/src/auth.ts`` (threat-model style, no ``/codebase/`` marker)
    """
    normalized = str(file_hint or "").replace("\\", "/").strip().strip("/")
    if not normalized:
        return None

    if _CODEBASE_MARKER in normalized:
        repo_prefix, suffix = normalized.split(_CODEBASE_MARKER, 1)
        repo_prefix = repo_prefix.strip("/")
        suffix = suffix.lstrip("/")
        if repo_prefix and suffix and "/" in repo_prefix:
            return repo_prefix, suffix
        return None

    parts = [p for p in normalized.split("/") if p]
    if len(parts) >= 3 and parts[0] not in _WORKSPACE_PATH_MARKERS and not parts[1].isdigit():
        owner, repo_name = parts[0], parts[1]
        inner = "/".join(parts[2:])
        if owner and repo_name and inner:
            return f"{owner}/{repo_name}", inner

    return None


def _repo_dir_name_candidates(repo_name: str) -> list[str]:
    raw = (repo_name or "").strip().replace("\\", "/")
    if not raw:
        return []
    variants = [
        raw,
        raw.replace("/", "_"),
        raw.replace("/", "-"),
        raw.split("/")[-1],
    ]
    deduped: list[str] = []
    for item in variants:
        cleaned = item.strip().strip("/")
        if cleaned and cleaned not in deduped:
            deduped.append(cleaned)
    return deduped


def workspace_path_for_repo_file(
    project_id: int,
    repo_full_name: str,
    path_inside_repo: str,
    *,
    org_id: int | None = None,
) -> Path:
    """Return the on-disk path AutoFix uses for a repo-qualified file."""
    root = repos_root(project_id, org_id=org_id)
    # Prefer the canonical owner/repo directory name used in finding paths.
    return root / repo_full_name / "codebase" / path_inside_repo


def collect_materialization_targets(findings: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Return {repo_full_name: {path_inside_repo, ...}} from finding locations."""
    targets: dict[str, set[str]] = {}
    for finding in findings or []:
        hints: list[str] = []
        file_path = str(finding.get("file_path") or "").strip()
        if file_path:
            hints.append(file_path)
        for loc in finding.get("locations") or []:
            if isinstance(loc, dict):
                hint = str(loc.get("file") or "").strip()
                if hint:
                    hints.append(hint)
        for hint in hints:
            parsed = parse_repo_qualified_path(hint)
            if parsed is None:
                continue
            repo, inner = parsed
            targets.setdefault(repo, set()).add(inner)
    return targets


async def materialize_findings_sources(
    project_id: int,
    findings: list[dict[str, Any]],
    *,
    org_id: int | None = None,
) -> dict[str, Any]:
    """Fetch source files from VFS and write them under project repos/.

    Returns a summary dict with materialized/skipped/failed counts.
    """
    from project_analysis.vfs_tools import _get_context

    targets = collect_materialization_targets(findings)
    summary: dict[str, Any] = {
        "requested_files": sum(len(v) for v in targets.values()),
        "materialized": 0,
        "skipped_existing": 0,
        "failed": 0,
        "repos": len(targets),
        "vfs_available": False,
    }
    if not targets:
        return summary

    context = _get_context(project_id)
    if context is None:
        logger.info(
            "AutoFix VFS materializer: no VFS context for project_id=%s — skipping prefetch",
            project_id,
        )
        return summary

    summary["vfs_available"] = True
    from services.vcs_content_service import get_vcs_content_service

    svc = get_vcs_content_service()

    for repo_full_name, paths in sorted(targets.items()):
        session = context.get_session(repo_full_name)
        if session is None:
            logger.warning(
                "AutoFix VFS materializer: repo %r not in VFS context for project_id=%s",
                repo_full_name,
                project_id,
            )
            summary["failed"] += len(paths)
            continue

        dest_paths = {
            inner: workspace_path_for_repo_file(project_id, repo_full_name, inner, org_id=org_id)
            for inner in paths
        }
        to_fetch = [inner for inner, dest in dest_paths.items() if not dest.is_file()]
        summary["skipped_existing"] += len(paths) - len(to_fetch)
        if not to_fetch:
            continue

        try:
            contents = await svc.read_files_batch(session, sorted(to_fetch))
        except Exception as exc:
            logger.warning(
                "AutoFix VFS materializer: batch read failed for %s project_id=%s: %s",
                repo_full_name,
                project_id,
                exc,
            )
            summary["failed"] += len(to_fetch)
            continue

        for inner, dest in dest_paths.items():
            if dest.is_file():
                continue
            content = contents.get(inner)
            if content is None:
                summary["failed"] += 1
                continue
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
                summary["materialized"] += 1
            except OSError as exc:
                logger.warning("AutoFix VFS materializer: write failed for %s: %s", dest, exc)
                summary["failed"] += 1

    logger.info(
        "AutoFix VFS materializer project_id=%s: materialized=%s skipped=%s failed=%s repos=%s",
        project_id,
        summary["materialized"],
        summary["skipped_existing"],
        summary["failed"],
        summary["repos"],
    )
    return summary


def materialize_findings_sources_sync(
    project_id: int,
    findings: list[dict[str, Any]],
    *,
    org_id: int | None = None,
) -> dict[str, Any]:
    """Sync wrapper for CLI / sync AutoFix entrypoints."""
    return _run_async(
        materialize_findings_sources(project_id, findings, org_id=org_id),
    )


async def materialize_single_source(
    project_id: int,
    file_hint: str,
    *,
    org_id: int | None = None,
) -> Path | None:
    """Materialize one repo-qualified path on demand; return local path if available."""
    parsed = parse_repo_qualified_path(file_hint)
    if parsed is None:
        return None
    repo_full_name, path_inside_repo = parsed
    dest = workspace_path_for_repo_file(project_id, repo_full_name, path_inside_repo, org_id=org_id)
    if dest.is_file():
        return dest

    from project_analysis.vfs_tools import _get_context

    context = _get_context(project_id)
    if context is None:
        return None

    session = context.get_session(repo_full_name)
    if session is None:
        return None

    from services.vcs_content_service import get_vcs_content_service

    try:
        content = await get_vcs_content_service().read_file(session, path_inside_repo)
    except Exception as exc:
        logger.debug(
            "AutoFix on-demand VFS read failed project_id=%s %s/%s: %s",
            project_id,
            repo_full_name,
            path_inside_repo,
            exc,
        )
        return None

    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content, encoding="utf-8")
    except OSError as exc:
        logger.warning("AutoFix on-demand VFS write failed for %s: %s", dest, exc)
        return None
    return dest


def materialize_single_source_sync(
    project_id: int,
    file_hint: str,
    *,
    org_id: int | None = None,
) -> Path | None:
    return _run_async(
        materialize_single_source(project_id, file_hint, org_id=org_id),
    )


def _run_async(coro: Any) -> Any:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    if loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return loop.run_until_complete(coro)
