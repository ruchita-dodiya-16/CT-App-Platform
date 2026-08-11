"""VFS MCP Tools — virtual filesystem tools for zero-clone code access.

These tools replace the filesystem-based Read/Glob/Grep tools that agents
previously used against locally cloned code.  All file access goes through
``VCSContentService`` which fetches content from VCS APIs and caches in Redis.

Tool functions are plain async (or sync) callables registered with the agent
framework.  Each tool receives a ``project_id`` (already known by agents from
the system prompt) and a ``repo`` identifier (full_name like ``"owner/repo"``).

Context registration:
    Call ``register_vfs_context(project_id, context)`` at the start of an
    analysis run.  Tools look up the context via ``_get_context()``.

Reliability:
    Transient VCS errors (rate limits, timeouts, 5xx) are retried with
    exponential backoff (up to ``_VFS_MAX_RETRIES`` attempts).  Per-project
    metrics are accumulated in ``_metrics_registry`` and can be retrieved via
    ``get_vfs_metrics(project_id)``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Retry configuration
# ---------------------------------------------------------------------------

_VFS_MAX_RETRIES: int = 3        # total attempts (1 original + 2 retries)
_VFS_RETRY_BASE_SECONDS: float = 0.5   # initial backoff
_VFS_RETRY_MAX_SECONDS: float = 2.0    # cap per attempt

# HTTP status codes / exception patterns that warrant a retry
_RETRYABLE_STATUS_CODES = frozenset({408, 429, 500, 502, 503, 504})


def _is_retryable(exc: Exception) -> bool:
    """Return True for transient errors that should trigger a VFS retry."""
    msg = str(exc).lower()
    return (
        "timeout" in msg
        or "rate limit" in msg
        or "429" in msg
        or "503" in msg
        or "502" in msg
        or "500" in msg
        or "connection" in msg
    )


async def _retry_vfs(coro_factory, *, label: str = "") -> Any:
    """Run coro_factory() with retries on transient errors.

    ``coro_factory`` is a zero-argument callable that returns a new coroutine
    each time it is called.
    """
    last_exc: Exception | None = None
    for attempt in range(_VFS_MAX_RETRIES):
        try:
            return await coro_factory()
        except FileNotFoundError:
            raise  # Not retryable
        except Exception as exc:
            last_exc = exc
            if attempt + 1 >= _VFS_MAX_RETRIES or not _is_retryable(exc):
                raise
            delay = min(_VFS_RETRY_BASE_SECONDS * (2 ** attempt), _VFS_RETRY_MAX_SECONDS)
            logger.warning(
                "VFS transient error (attempt %d/%d) for %s — %s — retrying in %.1fs",
                attempt + 1, _VFS_MAX_RETRIES, label, exc, delay,
            )
            await asyncio.sleep(delay)
    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Per-project VFS metrics
# ---------------------------------------------------------------------------


@dataclass
class VFSMetrics:
    """Accumulated I/O metrics for a single project analysis run."""

    files_listed: int = 0
    files_read: int = 0
    failed_reads: int = 0
    timeout_count: int = 0
    total_ms: float = 0.0
    retry_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "vfs_files_listed": self.files_listed,
            "vfs_files_read": self.files_read,
            "vfs_failed_reads": self.failed_reads,
            "vfs_timeout_count": self.timeout_count,
            "vfs_total_ms": round(self.total_ms, 1),
            "vfs_retry_count": self.retry_count,
        }


_metrics_registry: Dict[str, VFSMetrics] = {}


def _get_metrics(project_id: int) -> VFSMetrics:
    key = str(project_id)
    if key not in _metrics_registry:
        _metrics_registry[key] = VFSMetrics()
    return _metrics_registry[key]


def get_vfs_metrics(project_id: int) -> VFSMetrics:
    """Return accumulated VFS metrics for *project_id* (read-only view)."""
    return _metrics_registry.get(str(project_id), VFSMetrics())


# ---------------------------------------------------------------------------
# Context registry  — keyed by str(project_id)
# ---------------------------------------------------------------------------

_context_registry: Dict[str, Any] = {}  # str(project_id) -> VFSAnalysisContext
# Cooperative stage deadline (time.monotonic()) for bounded VFS tool I/O per project.
_deadline_registry: Dict[str, float] = {}
# NOTE: Keyed by project_id (not analysis run ID). Two concurrent PR analyses
# on the same project will share this slot, with the second overwriting the first.
# This is a known limitation. The per-PR Redis lock prevents duplicate runs for
# the same PR, but cannot prevent two different PRs on the same project from
# running simultaneously. A future improvement will key by (project_id, pr_number).


def register_vfs_context(project_id: int, context: Any) -> None:
    """Register a VFSAnalysisContext so VFS tools can look it up by project_id."""
    key = str(project_id)
    _context_registry[key] = context
    logger.debug("vfs_tools: registered context for project %s", project_id)


def unregister_vfs_context(project_id: int) -> None:
    """Remove a context from the registry (call at analysis end).

    Logs final VFS metrics before clearing the registry entry.
    """
    key = str(project_id)
    _context_registry.pop(key, None)
    _deadline_registry.pop(key, None)
    # Log and clear metrics
    metrics = _metrics_registry.pop(key, None)
    if metrics and (metrics.files_read + metrics.files_listed) > 0:
        logger.info(
            "VFS metrics for project %s: %s",
            project_id,
            metrics.to_dict(),
        )
    logger.debug("vfs_tools: unregistered context for project %s", project_id)


def set_vfs_project_deadline(project_id: int, deadline_monotonic: float | None) -> None:
    """Set cooperative I/O deadline for VFS tools (``time.monotonic()`` value)."""
    key = str(project_id)
    if deadline_monotonic is None:
        _deadline_registry.pop(key, None)
    else:
        _deadline_registry[key] = deadline_monotonic


def get_vfs_project_deadline(project_id: int) -> float | None:
    """Return the active VFS tool deadline for *project_id*, if any."""
    return _deadline_registry.get(str(project_id))


def _get_context(project_id: int) -> Optional[Any]:
    return _context_registry.get(str(project_id))


# ---------------------------------------------------------------------------
# Tool functions
# ---------------------------------------------------------------------------


async def vfs_read_file(project_id: int, repo: str, path: str) -> str:
    """Read a single file from the virtual filesystem.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).
        repo: Full repo name (``"owner/repo"``).
        path: File path relative to repo root.

    Returns:
        File content as a string, or an ``ERROR: ...`` message.
    """
    context = _get_context(project_id)
    if context is None:
        return f"ERROR: No VFS context registered for project {project_id!r}. Ensure project_id is correct."

    session = context.get_session(repo)
    if session is None:
        return f"ERROR: Repo {repo!r} not found in VFS context"

    metrics = _get_metrics(project_id)
    t0 = time.monotonic()
    try:
        from services.vcs_content_service import get_vcs_content_service

        svc = get_vcs_content_service()
        result = await _retry_vfs(lambda: svc.read_file(session, path), label=f"{repo}/{path}")
        metrics.files_read += 1
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return result
    except FileNotFoundError as exc:
        metrics.failed_reads += 1
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return f"ERROR: {exc}"
    except Exception as exc:
        metrics.failed_reads += 1
        metrics.total_ms += (time.monotonic() - t0) * 1000
        if "timeout" in str(exc).lower():
            metrics.timeout_count += 1
        logger.warning("vfs_read_file: error for %s/%s — %s", repo, path, exc)
        return f"ERROR: {exc}"


async def vfs_glob(project_id: int, repo: str, pattern: str) -> str:
    """Glob files in the repo tree matching *pattern*.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).
        repo: Full repo name (``"owner/repo"``).
        pattern: Glob pattern (e.g. ``"**/*.py"``).

    Returns:
        Newline-separated list of matching paths, or empty string.
    """
    context = _get_context(project_id)
    if context is None:
        return f"ERROR: No VFS context registered for project {project_id!r}"

    session = context.get_session(repo)
    if session is None:
        return f"ERROR: Repo {repo!r} not found in VFS context"

    metrics = _get_metrics(project_id)
    t0 = time.monotonic()
    try:
        from services.vcs_content_service import get_vcs_content_service

        svc = get_vcs_content_service()
        paths = await _retry_vfs(lambda: svc.glob_files(session, pattern), label=f"{repo}:{pattern}")
        metrics.files_listed += len(paths)
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return "\n".join(paths)
    except Exception as exc:
        metrics.failed_reads += 1
        metrics.total_ms += (time.monotonic() - t0) * 1000
        logger.warning("vfs_glob: error for %s pattern=%s — %s", repo, pattern, exc)
        return f"ERROR: {exc}"


async def vfs_grep(
    project_id: int,
    repo: str,
    pattern: str,
    file_glob: str = "",
) -> str:
    """Grep files in the repo for *pattern*.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).
        repo: Full repo name.
        pattern: Python regex pattern.
        file_glob: Optional fnmatch glob to filter which files are searched.

    Returns:
        Formatted matches as ``"path:line: content"`` lines, or empty string.
    """
    context = _get_context(project_id)
    if context is None:
        return f"ERROR: No VFS context registered for project {project_id!r}"

    session = context.get_session(repo)
    if session is None:
        return f"ERROR: Repo {repo!r} not found in VFS context"

    metrics = _get_metrics(project_id)
    t0 = time.monotonic()
    try:
        from services.vcs_content_service import get_vcs_content_service
        from services.vcs_grep_policy import format_grep_tool_output

        svc = get_vcs_content_service()
        deadline = get_vfs_project_deadline(project_id)
        result = await _retry_vfs(
            lambda: svc.grep_files(session, pattern, file_glob=file_glob or None, deadline_monotonic=deadline),
            label=f"{repo}:grep:{pattern}",
        )
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return format_grep_tool_output(result)
    except ValueError as exc:
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return f"ERROR: {exc}"
    except Exception as exc:
        metrics.failed_reads += 1
        metrics.total_ms += (time.monotonic() - t0) * 1000
        if "timeout" in str(exc).lower():
            metrics.timeout_count += 1
        logger.warning("vfs_grep: error for %s pattern=%s — %s", repo, pattern, exc)
        return f"ERROR: {exc}"


async def vfs_list_directory(project_id: int, repo: str, path: str = "") -> str:
    """List directory contents from the cached tree index.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).
        repo: Full repo name.
        path: Directory path relative to repo root (empty = root).

    Returns:
        Formatted directory listing (one entry per line: ``type  name``).
    """
    context = _get_context(project_id)
    if context is None:
        return f"ERROR: No VFS context registered for project {project_id!r}"

    session = context.get_session(repo)
    if session is None:
        return f"ERROR: Repo {repo!r} not found in VFS context"

    metrics = _get_metrics(project_id)
    t0 = time.monotonic()
    try:
        from services.vcs_content_service import get_vcs_content_service

        svc = get_vcs_content_service()
        entries = await _retry_vfs(lambda: svc.list_directory(session, path), label=f"{repo}/{path}")
        metrics.files_listed += len(entries)
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return "\n".join(f"{e['type']:<6}  {e['name']}" for e in entries)
    except Exception as exc:
        metrics.failed_reads += 1
        metrics.total_ms += (time.monotonic() - t0) * 1000
        logger.warning("vfs_list_directory: error for %s path=%s — %s", repo, path, exc)
        return f"ERROR: {exc}"


async def vfs_read_files_batch(
    project_id: int,
    repo: str,
    paths: List[str],
) -> str:
    """Batch-read multiple files from the repository.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).
        repo: Full repo name.
        paths: List of file paths relative to repo root.

    Returns:
        JSON string mapping path -> content for successfully read files.
    """
    context = _get_context(project_id)
    if context is None:
        return json.dumps({"error": f"No VFS context registered for project {project_id!r}"})

    session = context.get_session(repo)
    if session is None:
        return json.dumps({"error": f"Repo {repo!r} not found in VFS context"})

    if not paths:
        return json.dumps({})

    metrics = _get_metrics(project_id)
    t0 = time.monotonic()
    try:
        from services.vcs_content_service import get_vcs_content_service

        svc = get_vcs_content_service()
        result = await _retry_vfs(lambda: svc.read_files_batch(session, paths), label=f"{repo}:batch:{len(paths)}")
        metrics.files_read += len(result)
        metrics.total_ms += (time.monotonic() - t0) * 1000
        return json.dumps(result)
    except Exception as exc:
        metrics.failed_reads += len(paths)
        metrics.total_ms += (time.monotonic() - t0) * 1000
        if "timeout" in str(exc).lower():
            metrics.timeout_count += 1
        logger.warning("vfs_read_files_batch: error for %s — %s", repo, exc)
        return json.dumps({"error": str(exc)})


async def vfs_get_repo_info(project_id: int, repo: str) -> str:
    """Return metadata about the repo session.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).
        repo: Full repo name.

    Returns:
        Formatted string with owner, repo, ref, provider, tree size.
    """
    context = _get_context(project_id)
    if context is None:
        return f"ERROR: No VFS context registered for project {project_id!r}"

    session = context.get_session(repo)
    if session is None:
        return f"ERROR: Repo {repo!r} not found in VFS context"

    blob_count = sum(1 for e in session.tree if e.get("type") == "blob")
    return (
        f"Repo: {session.full_name}\n"
        f"Provider: {session.provider}\n"
        f"Ref: {session.ref}\n"
        f"Files (blobs): {blob_count}\n"
        f"Session ID: {session.session_id}"
    )


async def vfs_list_repos(project_id: int) -> str:
    """Return all repos registered in the current VFS context for this project.

    Args:
        project_id: The current analysis project ID (shown in the system prompt).

    Returns:
        Newline-separated list of full repo names.
    """
    context = _get_context(project_id)
    if context is None:
        return f"ERROR: No VFS context registered for project {project_id!r}"

    return "\n".join(context.list_repos())
