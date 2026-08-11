"""VCS Content Service — zero-clone code access through VCS provider APIs.

Replaces local filesystem reads with on-demand VCS API retrieval.  All
file content is served from a two-level cache:

1. **Redis L1** — tree index and file blobs, keyed by ref SHA.
2. **In-memory** — per-process RepoSession object holds the decoded tree.

Key design decisions:
- Tree is fetched once per repo per analysis run (1 API call on GitHub).
- File content is fetched on first access and cached in Redis by SHA.
- Binary files and files exceeding MAX_FILE_SIZE_BYTES are excluded.
- All VCS I/O goes through ``VCSRateLimiter`` for adaptive backoff.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from services.vcs_grep_policy import (
    MAX_GREP_CONCURRENT,
    MAX_GREP_MATCHES,
    GrepFilesResult,
    compile_grep_pattern,
    effective_grep_deadline,
    resolve_grep_candidate_paths,
)

logger = logging.getLogger(__name__)

# Files larger than this threshold (bytes) are excluded from the tree index
MAX_FILE_SIZE_BYTES = 512 * 1024  # 512 KB

# Known binary extensions that should never be fetched as text
BINARY_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".svg",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".tgz",
        ".bz2",
        ".xz",
        ".7z",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".whl",
        ".egg",
        ".pyc",
        ".pyo",
        ".class",
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mov",
        ".ttf",
        ".otf",
        ".woff",
        ".woff2",
        ".eot",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".bin",
        ".dat",
        ".lock",
    }
)

# Redis TTLs
_TREE_TTL = 7200  # 2 hours
_FILE_TTL = 7200  # 2 hours


def _is_binary(path: str) -> bool:
    """Return True if the file extension is a known binary type."""
    dot = path.rfind(".")
    if dot == -1:
        return False
    return path[dot:].lower() in BINARY_EXTENSIONS


def _path_hash(path: str) -> str:
    return hashlib.sha256(path.encode()).hexdigest()[:32]


@dataclass
class RepoSession:
    """Immutable handle representing one repo at a fixed ref within an analysis run."""

    session_id: str
    org_id: int
    owner: str
    repo: str
    ref: str
    full_name: str
    provider: str
    tree: List[Dict[str, Any]]
    created_at: datetime
    tree_cache_key: str
    file_cache_prefix: str


class VCSContentService:
    """Zero-clone code access: all file operations go through VCS APIs.

    Instantiate once per process and share across all analysis runs.  Each
    analysis run creates its own ``RepoSession`` objects (one per repo) via
    ``init_repo_session()``.
    """

    def __init__(self, redis_client: Optional[Any] = None) -> None:
        self._redis = redis_client
        self._rate_limiter = None  # lazy import to avoid circular deps

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def init_repo_session(
        self,
        org_id: int,
        owner: str,
        repo: str,
        ref: str,
        provider: str = "github",
    ) -> RepoSession:
        """Fetch the repo tree (or restore from cache) and return a RepoSession.

        Raises:
            RuntimeError: When no VCS plugin is configured for the org.
            RuntimeError: When the tree cannot be fetched after retries.
        """
        full_name = f"{owner}/{repo}"
        ref_sha = ref  # callers should resolve to SHA before calling

        tree_key = f"vcs:tree:{org_id}:{full_name}:{ref_sha[:8]}"
        file_prefix = f"vcs:file:{org_id}:{full_name}:{ref_sha[:8]}:"

        # L1: try Redis cache — empty list treated as a miss (stale/invalid entry)
        tree = await self._get_cached_tree(tree_key)
        if not tree:
            # Fetch from VCS API
            plugin, token = await self._get_plugin_and_token(org_id, repo_full_name=full_name)
            limiter = self._get_rate_limiter()
            async with limiter.acquire(provider, org_id):
                raw_tree = await plugin.get_repository_tree(token, owner, repo, ref=ref)
            limiter.update_from_headers(provider, org_id, {})

            # Filter binary and large files
            tree = [
                entry
                for entry in raw_tree
                if entry.get("type") == "blob"
                and not _is_binary(entry.get("path", ""))
                and (entry.get("size") or 0) <= MAX_FILE_SIZE_BYTES
            ] + [entry for entry in raw_tree if entry.get("type") == "tree"]

            if tree:  # never cache an empty tree
                await self._cache_tree(tree_key, tree)

        return RepoSession(
            session_id=str(uuid.uuid4()),
            org_id=org_id,
            owner=owner,
            repo=repo,
            ref=ref,
            full_name=full_name,
            provider=provider,
            tree=tree,
            created_at=datetime.now(timezone.utc),
            tree_cache_key=tree_key,
            file_cache_prefix=file_prefix,
        )

    # ------------------------------------------------------------------
    # File operations
    # ------------------------------------------------------------------

    async def read_file(self, session: RepoSession, path: str) -> str:
        """Return decoded text content for a single file.

        Raises:
            FileNotFoundError: If the path is not present in the tree or is binary.
        """
        if _is_binary(path):
            raise FileNotFoundError(f"Binary file excluded from VFS: {path}")

        blob_paths = {e["path"] for e in session.tree if e.get("type") == "blob"}
        if path not in blob_paths:
            raise FileNotFoundError(f"Path not found in repo tree: {path}")

        cache_key = f"{session.file_cache_prefix}{_path_hash(path)}"
        cached = await self._get_cached_file(cache_key)
        if cached is not None:
            return cached

        plugin, token = await self._get_plugin_and_token(session.org_id, repo_full_name=session.full_name)
        limiter = self._get_rate_limiter()
        async with limiter.acquire(session.provider, session.org_id):
            result = await plugin.get_file_content(token, session.owner, session.repo, path, ref=session.ref)

        content = result.get("content", "")
        await self._cache_file(cache_key, content)
        return content

    async def read_files_batch(self, session: RepoSession, paths: List[str]) -> Dict[str, str]:
        """Fetch multiple files concurrently; return {path: content} mapping.

        Files that fail (not found, binary, API error) are silently skipped.
        """
        if not paths:
            return {}

        async def _fetch(path: str) -> tuple[str, Optional[str]]:
            try:
                content = await self.read_file(session, path)
                return path, content
            except Exception as exc:
                logger.debug("read_files_batch: skipping %s — %s", path, exc)
                return path, None

        results = await asyncio.gather(*[_fetch(p) for p in paths])
        return {path: content for path, content in results if content is not None}

    async def glob_files(self, session: RepoSession, pattern: str) -> List[str]:
        """Return all blob paths in the tree that match *pattern* (fnmatch glob).

        Only ``type == "blob"`` entries are returned (directories are excluded).

        Supports ``**`` glob patterns: ``**/*.py`` matches ``.py`` files at any
        depth, including root-level files (e.g. ``main.py``). ``fnmatch`` alone
        does not handle this because ``**/*.py`` requires at least one ``/``,
        so we also try the pattern with the leading ``**/`` stripped.
        """
        # Strip leading **/ so root-level files also match patterns like **/*.py
        stripped = pattern[3:] if pattern.startswith("**/") else None
        return [
            entry["path"]
            for entry in session.tree
            if entry.get("type") == "blob"
            and (
                fnmatch.fnmatch(entry["path"], pattern)
                or (stripped and fnmatch.fnmatch(entry["path"], stripped))
            )
        ]

    async def grep_files(
        self,
        session: RepoSession,
        pattern: str,
        file_glob: Optional[str] = None,
        *,
        deadline_monotonic: Optional[float] = None,
    ) -> GrepFilesResult:
        """Regex search across text files with bounded API use.

        When *file_glob* is omitted, only runtime/deployment config paths are
        considered (see ``vcs_grep_policy.DEFAULT_RUNTIME_GREP_GLOBS``).
        Scans are capped by ``VFS_GREP_MAX_FILES`` / ``VFS_GREP_MAX_MATCHES``,
        run concurrently up to ``VFS_GREP_MAX_CONCURRENT``, and stop cooperatively
        when *deadline_monotonic* is reached.

        Args:
            session: Active repo session.
            pattern: Python regex pattern to search for.
            file_glob: Optional fnmatch glob to restrict which files are searched.
            deadline_monotonic: ``time.monotonic()`` deadline for cooperative stop.

        Returns:
            ``GrepFilesResult`` with matches and truncation metadata.
        """
        blob_paths = [e["path"] for e in session.tree if e.get("type") == "blob"]
        candidates, applied_globs, candidate_count, truncated_files = resolve_grep_candidate_paths(
            blob_paths, file_glob=file_glob
        )

        if not candidates:
            return GrepFilesResult(
                matches=[],
                scanned_files=0,
                candidate_files=candidate_count,
                truncated_files=truncated_files,
                truncated_matches=False,
                applied_file_globs=applied_globs,
                deadline_exceeded=False,
            )

        try:
            compiled = compile_grep_pattern(pattern)
        except re.error as exc:
            raise ValueError(f"Invalid grep pattern: {exc}") from exc

        grep_deadline = effective_grep_deadline(deadline_monotonic)
        matches: List[Dict[str, Any]] = []
        scanned = 0
        truncated_matches = False
        deadline_exceeded = False
        sem = asyncio.Semaphore(MAX_GREP_CONCURRENT)

        async def _scan_one(path: str) -> List[Dict[str, Any]]:
            if grep_deadline is not None and time.monotonic() >= grep_deadline:
                return []
            async with sem:
                if grep_deadline is not None and time.monotonic() >= grep_deadline:
                    return []
                try:
                    content = await self.read_file(session, path)
                except Exception:
                    return []
                found: List[Dict[str, Any]] = []
                for line_no, line in enumerate(content.splitlines(), start=1):
                    if compiled.search(line):
                        found.append({"path": path, "line": line_no, "content": line})
                return found

        idx = 0
        while idx < len(candidates):
            if grep_deadline is not None and time.monotonic() >= grep_deadline:
                deadline_exceeded = True
                break
            if len(matches) >= MAX_GREP_MATCHES:
                truncated_matches = True
                break

            batch = candidates[idx : idx + MAX_GREP_CONCURRENT]
            idx += len(batch)
            try:
                batch_results = await asyncio.gather(
                    *[_scan_one(path) for path in batch],
                    return_exceptions=True,
                )
            except asyncio.CancelledError:
                deadline_exceeded = True
                break

            for path, path_matches in zip(batch, batch_results):
                if isinstance(path_matches, BaseException):
                    if isinstance(path_matches, asyncio.CancelledError):
                        deadline_exceeded = True
                    logger.debug("grep_files: skip %s — %s", path, path_matches)
                    continue
                scanned += 1
                for entry in path_matches:
                    if len(matches) >= MAX_GREP_MATCHES:
                        truncated_matches = True
                        break
                    matches.append(entry)
                if truncated_matches or deadline_exceeded:
                    break

        if scanned < len(candidates) and (deadline_exceeded or truncated_matches):
            truncated_files = True

        return GrepFilesResult(
            matches=matches,
            scanned_files=scanned,
            candidate_files=candidate_count,
            truncated_files=truncated_files,
            truncated_matches=truncated_matches,
            applied_file_globs=applied_globs,
            deadline_exceeded=deadline_exceeded,
        )

    async def list_directory(self, session: RepoSession, path: str = "") -> List[Dict[str, Any]]:
        """List immediate children of *path* from the cached tree index.

        Returns entries with ``name``, ``type`` (``"blob"`` or ``"tree"``), and ``path``.
        """
        prefix = path.rstrip("/") + "/" if path else ""
        seen: Dict[str, str] = {}  # name -> type

        for entry in session.tree:
            entry_path: str = entry.get("path", "")
            if not entry_path.startswith(prefix):
                continue
            remainder = entry_path[len(prefix) :]
            if not remainder:
                continue
            # Immediate child: no further "/" in remainder
            parts = remainder.split("/", 1)
            child_name = parts[0]
            if not child_name:
                continue
            child_type = "tree" if len(parts) > 1 else entry.get("type", "blob")
            seen[child_name] = child_type

        return [{"name": name, "type": typ, "path": f"{prefix}{name}"} for name, typ in sorted(seen.items())]

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_rate_limiter(self):
        if self._rate_limiter is None:
            from services.vcs_rate_limiter import get_rate_limiter

            self._rate_limiter = get_rate_limiter()
        return self._rate_limiter

    async def _get_plugin_and_token(self, org_id: int, repo_full_name: Optional[str] = None):
        """Resolve the VCS plugin and a valid access token for *org_id*.

        When *repo_full_name* is provided, the token is resolved for the
        specific installation that covers that repo (supports multi-org GitHub).

        Raises:
            RuntimeError: If no VCS plugin is configured.
        """
        from services.vcs_integration_service import VCSIntegrationService

        plugin = VCSIntegrationService.get_vcs_plugin(org_id)
        if plugin is None:
            raise RuntimeError(f"No VCS plugin configured for org {org_id}")

        token_result = await VCSIntegrationService.get_valid_token(org_id, repo_full_name=repo_full_name)
        if token_result is None:
            raise RuntimeError(
                f"Unable to obtain VCS token for org {org_id}" + (f" repo {repo_full_name}" if repo_full_name else "")
            )

        return plugin, token_result

    async def _get_cached_tree(self, key: str) -> Optional[List[Dict[str, Any]]]:
        if self._redis is None:
            return None
        try:
            raw = self._redis.get(key)
            if raw:
                return json.loads(raw)
        except Exception as exc:
            logger.debug("_get_cached_tree: Redis error (non-fatal): %s", exc)
        return None

    async def _cache_tree(self, key: str, tree: List[Dict[str, Any]]) -> None:
        if self._redis is None:
            return
        try:
            self._redis.setex(key, _TREE_TTL, json.dumps(tree))
        except Exception as exc:
            logger.debug("_cache_tree: Redis error (non-fatal): %s", exc)

    async def _get_cached_file(self, key: str) -> Optional[str]:
        if self._redis is None:
            return None
        try:
            raw = self._redis.get(key)
            if raw:
                return raw if isinstance(raw, str) else raw.decode()
        except Exception as exc:
            logger.debug("_get_cached_file: Redis error (non-fatal): %s", exc)
        return None

    async def _cache_file(self, key: str, content: str) -> None:
        if self._redis is None:
            return
        try:
            self._redis.setex(key, _FILE_TTL, content)
        except Exception as exc:
            logger.debug("_cache_file: Redis error (non-fatal): %s", exc)


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_instance: Optional[VCSContentService] = None


def get_vcs_content_service() -> VCSContentService:
    """Return the process-global VCSContentService singleton."""
    global _instance
    if _instance is None:
        try:
            from core.redis_pool import get_redis

            redis_client = get_redis()
        except Exception:
            redis_client = None
        _instance = VCSContentService(redis_client=redis_client)
    return _instance
