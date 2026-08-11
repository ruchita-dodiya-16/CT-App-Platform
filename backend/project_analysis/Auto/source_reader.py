"""AutoFix VFS Source Reader — primary source access layer for AutoFix.

Reads source code directly from the registered VFS context (VCSContentService)
without requiring a local repo clone or disk materialization.

Source resolution order:
  1. VFS / VCSContentService (primary) — zero-clone, reads from VCS API + Redis cache
  2. Materialized workspace path (fallback) — on-disk files written by vfs_source_materializer
  3. Local / absolute path (legacy fallback) — for local-clone mode or pre-materialized repos

AutoFix codemods that require a real on-disk file receive a temporary file written from the
VFS-sourced text; the repo-relative path is preserved for diff headers and PR creation.

Flow:
  VFS primary → materialized/local fallback → temp validation workspace → patch/validate/tier/apply
"""

from __future__ import annotations

import logging
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from project_analysis.Auto.vfs_source_materializer import parse_repo_qualified_path

# Language detection by file extension (mirrors engine._language_from_path)
_SUFFIX_TO_LANGUAGE: dict[str, str] = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".java": "java",
    ".go": "go",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".json": "json",
    ".toml": "toml",
    ".tf": "terraform",
    ".sh": "shell",
    ".bash": "shell",
    ".rb": "ruby",
    ".rs": "rust",
    ".cs": "csharp",
    ".php": "php",
    ".env": "env",
    ".conf": "config",
    ".cfg": "config",
    ".ini": "config",
}

# Special filenames that don't have a conventional extension
_FILENAME_TO_LANGUAGE: dict[str, str] = {
    "dockerfile": "dockerfile",
    "docker-compose.yml": "yaml",
    "docker-compose.yaml": "yaml",
    ".env": "env",
    ".env.example": "env",
    ".env.local": "env",
    ".env.test": "env",
    ".env.production": "env",
    ".env.staging": "env",
    "makefile": "makefile",
    "jenkinsfile": "groovy",
}

# Maximum number of context lines to include in a snippet around vulnerable lines
_SNIPPET_CONTEXT_LINES = 10


def _language_from_suffix(suffix: str) -> str:
    return _SUFFIX_TO_LANGUAGE.get(suffix.lower(), "unknown")


def _language_from_filename(filename: str) -> str:
    """Detect language from the full filename (handles extensionless files like Dockerfile)."""
    name_lower = filename.lower()
    # Exact filename match first
    if name_lower in _FILENAME_TO_LANGUAGE:
        return _FILENAME_TO_LANGUAGE[name_lower]
    # Dockerfile variants: Dockerfile.prod, Dockerfile.dev, etc.
    if name_lower == "dockerfile" or name_lower.startswith("dockerfile."):
        return "dockerfile"
    # Fall back to suffix
    suffix = "." + name_lower.rsplit(".", 1)[-1] if "." in name_lower else ""
    return _language_from_suffix(suffix)


def _extract_snippet(source_text: str, start_line: int | None, end_line: int | None) -> str:
    """Return lines around [start_line, end_line] (1-indexed) with context."""
    if not source_text or start_line is None:
        return ""
    lines = source_text.splitlines()
    total = len(lines)
    s = max(0, start_line - 1 - _SNIPPET_CONTEXT_LINES)
    e = min(total, (end_line or start_line) + _SNIPPET_CONTEXT_LINES)
    return "\n".join(lines[s:e])


def _parse_line_range(line_str: str) -> tuple[int | None, int | None]:
    """Parse '18' or '18-24' into (start, end). Returns (None, None) on failure."""
    s = str(line_str or "").strip()
    if not s:
        return None, None
    if "-" in s:
        parts = s.split("-", 1)
        try:
            return int(parts[0]), int(parts[1])
        except ValueError:
            return None, None
    try:
        v = int(s)
        return v, v
    except ValueError:
        return None, None


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class AutoFixSourceContext:
    """Enriched source file context for one AutoFix finding.

    Carries everything the engine, codemods, LLM agents, and validators need:
    - The raw file text (``source_text``)
    - Repo-relative path metadata (``repo_full_name``, ``path_inside_repo``)
    - Language (``language``)
    - Vulnerable line range and surrounding snippet (``start_line``, ``end_line``, ``snippet``)
    - Provenance (``source_origin``) for audit logging
    - Structured debug metadata (``debug_metadata``)
    """

    repo_full_name: str
    """Full ``owner/repo`` name, e.g. ``'jash-CT/M1'``."""

    path_inside_repo: str
    """Repo-relative inner path, e.g. ``'src/auth.ts'``."""

    normalized_finding_path: str
    """The original finding path hint after normalization (useful for logging)."""

    source_text: str
    """Full decoded file content."""

    language: str
    """Detected language from the file extension, e.g. ``'typescript'``."""

    start_line: int | None = None
    """First vulnerable line (1-indexed), from finding location."""

    end_line: int | None = None
    """Last vulnerable line (1-indexed), from finding location."""

    snippet: str = ""
    """Lines surrounding the vulnerable region (populated automatically)."""

    source_origin: str = "vfs"
    """How this source was obtained: ``'vfs'`` | ``'materialized'`` | ``'local_fallback'``."""

    disk_path: Path | None = None
    """Real on-disk path when source was read from the local filesystem.

    Set for ``source_origin in ('materialized', 'local_fallback')``.
    ``None`` when content came purely from VFS (no local file was read).
    """

    debug_metadata: dict[str, Any] = field(default_factory=dict)
    """Structured debug info: paths tried, VFS errors, elapsed time, etc."""

    def repo_relative_posix(self) -> str:
        """Return ``'src/auth.ts'`` — the inner path, forward-slash separated."""
        return self.path_inside_repo.replace("\\", "/")

    def finding_path_posix(self) -> str:
        """Return ``'owner/repo/codebase/src/auth.ts'`` for use in diff headers."""
        return f"{self.repo_full_name}/codebase/{self.repo_relative_posix()}"


# ---------------------------------------------------------------------------
# Main source reader
# ---------------------------------------------------------------------------

class AutoFixSourceReader:
    """VFS-primary source access layer for AutoFix.

    Reads source files for findings directly from the registered VFS context
    (``VCSContentService``).  Falls back to on-disk materialized/local paths
    when VFS is unavailable or the read fails.

    Maintains a per-run in-memory cache keyed by ``(repo_full_name, path_inside_repo)``
    to avoid redundant VFS API calls across findings that reference the same file.
    """

    def __init__(self, project_id: int, org_id: int | None = None) -> None:
        self.project_id = project_id
        self.org_id = org_id
        self._cache: dict[tuple[str, str], AutoFixSourceContext] = {}
        # Tracks temp files written for codemods so callers can clean up if desired.
        self._temp_files: list[Path] = []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def read_source_for_finding(self, finding: dict[str, Any]) -> AutoFixSourceContext | None:
        """Read source code for a single finding.

        Tries path hints from ``locations[].file``, ``file_path``, and ``evidence``
        in priority order.  Returns an ``AutoFixSourceContext`` on success, or
        ``None`` when the source cannot be obtained through any available path.
        """
        hints = self._extract_path_hints(finding)
        if not hints:
            logger.debug(
                "AutoFixSourceReader: no path hints for finding id=%s project=%s",
                finding.get("id", "?"),
                self.project_id,
            )
            return None

        # Pull line range from the first location
        first_loc = (finding.get("locations") or [{}])[0] if finding.get("locations") else {}
        start_line, end_line = _parse_line_range(str(first_loc.get("lines", "") or first_loc.get("line", "")))

        for hint in hints:
            ctx = self._read_hint(hint, start_line=start_line, end_line=end_line)
            if ctx is not None:
                return ctx

        logger.debug(
            "AutoFixSourceReader: all %d hint(s) failed for finding id=%s project=%s — hints=%s",
            len(hints),
            finding.get("id", "?"),
            self.project_id,
            hints,
        )
        return None

    def read_file(self, repo: str, path: str) -> AutoFixSourceContext | None:
        """Read a specific ``(repo, inner_path)`` directly.

        Useful when the caller already knows the repo and path.
        """
        key = (repo, path)
        if key in self._cache:
            return self._cache[key]

        t0 = time.monotonic()
        content, origin, error = self._try_vfs(repo, path)
        elapsed = time.monotonic() - t0

        if content is None:
            logger.debug(
                "AutoFixSourceReader.read_file: VFS miss %s/%s project=%s (%s)",
                repo,
                path,
                self.project_id,
                error,
            )
            return None

        ctx = self._build_context(
            repo_full_name=repo,
            path_inside_repo=path,
            normalized_finding_path=f"{repo}/codebase/{path}",
            content=content,
            origin=origin,
            start_line=None,
            end_line=None,
            debug={"vfs_elapsed_s": round(elapsed, 4), "error": error},
        )
        self._cache[key] = ctx
        return ctx

    def batch_prefetch(self, findings: list[dict[str, Any]]) -> dict[tuple[str, str], AutoFixSourceContext]:
        """Batch-read all finding sources from VFS before per-finding processing.

        Uses ``read_files_batch`` to minimize round-trips.  Populates the internal
        cache so subsequent ``read_source_for_finding`` calls return cached results.

        Returns a mapping of ``(repo_full_name, path_inside_repo)`` → context for
        all successfully pre-fetched files.
        """
        from project_analysis.Auto.vfs_source_materializer import collect_materialization_targets

        targets = collect_materialization_targets(findings)
        if not targets:
            return {}

        from project_analysis.vfs_tools import _get_context

        context = _get_context(self.project_id)
        if context is None:
            logger.info(
                "AutoFixSourceReader.batch_prefetch: no VFS context for project_id=%s — skipping",
                self.project_id,
            )
            return {}

        from services.vcs_content_service import get_vcs_content_service

        svc = get_vcs_content_service()
        result: dict[tuple[str, str], AutoFixSourceContext] = {}

        for repo_full_name, paths in sorted(targets.items()):
            already_cached = {p for p in paths if (repo_full_name, p) in self._cache}
            to_fetch = sorted(p for p in paths if p not in already_cached)

            # Return cached entries
            for p in already_cached:
                result[(repo_full_name, p)] = self._cache[(repo_full_name, p)]

            if not to_fetch:
                continue

            session = context.get_session(repo_full_name)
            if session is None:
                logger.warning(
                    "AutoFixSourceReader.batch_prefetch: repo %r not in VFS context project_id=%s",
                    repo_full_name,
                    self.project_id,
                )
                continue

            t0 = time.monotonic()
            try:
                contents = _run_async(svc.read_files_batch(session, to_fetch))
            except Exception as exc:
                logger.warning(
                    "AutoFixSourceReader.batch_prefetch: batch read failed %s project_id=%s: %s",
                    repo_full_name,
                    self.project_id,
                    exc,
                )
                continue
            elapsed = time.monotonic() - t0

            for inner_path in to_fetch:
                content = contents.get(inner_path)
                if content is None:
                    continue
                ctx = self._build_context(
                    repo_full_name=repo_full_name,
                    path_inside_repo=inner_path,
                    normalized_finding_path=f"{repo_full_name}/codebase/{inner_path}",
                    content=content,
                    origin="vfs",
                    start_line=None,
                    end_line=None,
                    debug={"batch_elapsed_s": round(elapsed, 4), "batch_size": len(to_fetch)},
                )
                self._cache[(repo_full_name, inner_path)] = ctx
                result[(repo_full_name, inner_path)] = ctx

        logger.info(
            "AutoFixSourceReader.batch_prefetch project_id=%s: prefetched=%d repos=%d",
            self.project_id,
            len(result),
            len(targets),
        )
        return result

    def ensure_on_disk(self, ctx: AutoFixSourceContext) -> Path:
        """Return a real on-disk path for the source text in *ctx*.

        If the file is already materialized on disk (``source_origin in
        ('materialized', 'local_fallback')``), returns that path.  Otherwise
        writes the source text to a temporary file and returns its path.

        The returned path preserves the file's basename so language detection
        and diff headers remain correct.  Callers must not rely on the directory
        structure of temporary paths.
        """
        if ctx.source_origin in ("materialized", "local_fallback"):
            # Try the canonical workspace location first
            from project_analysis.Auto.vfs_source_materializer import workspace_path_for_repo_file

            candidate = workspace_path_for_repo_file(
                self.project_id,
                ctx.repo_full_name,
                ctx.path_inside_repo,
                org_id=self.org_id,
            )
            if candidate.is_file():
                return candidate

        # Write a temporary file that mirrors the basename (preserves extension)
        basename = Path(ctx.path_inside_repo).name
        tmp_dir = Path(tempfile.mkdtemp(prefix="autofix_vfs_"))
        tmp_file = tmp_dir / basename
        tmp_file.write_text(ctx.source_text, encoding="utf-8")
        self._temp_files.append(tmp_file)
        logger.debug(
            "AutoFixSourceReader.ensure_on_disk: wrote temp file %s (origin=%s)",
            tmp_file,
            ctx.source_origin,
        )
        return tmp_file

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _extract_path_hints(self, finding: dict[str, Any]) -> list[str]:
        """Return path hints from a finding, in preference order.

        Priority:
          1. ``locations[0].file``  (most specific, set by the threat model)
          2. ``file_path``          (top-level field)
          3. Additional ``locations[].file`` entries
          4. Evidence field paths if available
        """
        hints: list[str] = []
        seen: set[str] = set()

        def _add(h: str) -> None:
            h = h.strip().replace("\\", "/")
            if h and h not in seen:
                seen.add(h)
                hints.append(h)

        # 1. locations[0].file first
        for loc in finding.get("locations") or []:
            if isinstance(loc, dict):
                _add(str(loc.get("file") or ""))

        # 2. top-level file_path
        _add(str(finding.get("file_path") or ""))

        # 3. evidence embedded paths (best-effort)
        for ev in finding.get("evidence") or []:
            if isinstance(ev, dict):
                _add(str(ev.get("file") or ev.get("path") or ""))

        return hints

    def _read_hint(
        self,
        hint: str,
        *,
        start_line: int | None,
        end_line: int | None,
    ) -> AutoFixSourceContext | None:
        """Try to read a single path hint.  Returns None on complete failure."""
        parsed = parse_repo_qualified_path(hint)
        if parsed is None:
            # Not a repo-qualified path; try local/absolute fallback only
            return self._try_local_hint(hint, start_line=start_line, end_line=end_line)

        repo_full_name, path_inside_repo = parsed
        key = (repo_full_name, path_inside_repo)

        # Cache hit
        if key in self._cache:
            cached = self._cache[key]
            if start_line is not None and cached.start_line is None:
                # Re-use cached content but fill in line info
                snippet = _extract_snippet(cached.source_text, start_line, end_line)
                updated = AutoFixSourceContext(
                    repo_full_name=cached.repo_full_name,
                    path_inside_repo=cached.path_inside_repo,
                    normalized_finding_path=hint,
                    source_text=cached.source_text,
                    language=cached.language,
                    start_line=start_line,
                    end_line=end_line,
                    snippet=snippet,
                    source_origin=cached.source_origin,
                    debug_metadata={**cached.debug_metadata, "from_cache": True},
                )
                return updated
            return cached

        debug: dict[str, Any] = {
            "hint": hint,
            "repo": repo_full_name,
            "inner_path": path_inside_repo,
        }
        t0 = time.monotonic()

        # 1. VFS primary
        content, origin, vfs_error = self._try_vfs(repo_full_name, path_inside_repo)
        debug["vfs_elapsed_s"] = round(time.monotonic() - t0, 4)
        if vfs_error:
            debug["vfs_error"] = vfs_error

        # 2. Materialized / local fallback
        local_path: Path | None = None
        if content is None:
            t1 = time.monotonic()
            content, local_path = self._try_local_materialized(repo_full_name, path_inside_repo)
            debug["local_elapsed_s"] = round(time.monotonic() - t1, 4)
            if content is not None:
                origin = "materialized" if local_path else "local_fallback"
                debug["local_path"] = str(local_path) if local_path else None
            else:
                debug["local_found"] = False

        if content is None:
            logger.debug(
                "AutoFixSourceReader: source not found for %s/%s project_id=%s vfs_error=%s",
                repo_full_name,
                path_inside_repo,
                self.project_id,
                vfs_error,
            )
            return None

        ctx = self._build_context(
            repo_full_name=repo_full_name,
            path_inside_repo=path_inside_repo,
            normalized_finding_path=hint,
            content=content,
            origin=origin,
            start_line=start_line,
            end_line=end_line,
            debug=debug,
        )
        # Preserve the real on-disk path so downstream code (codemods, git
        # stage, apply_patch) can use the actual filesystem location directly.
        if local_path is not None:
            ctx.disk_path = local_path
        self._cache[key] = ctx
        logger.info(
            "AutoFixSourceReader: resolved %s/%s via %s project_id=%s",
            repo_full_name,
            path_inside_repo,
            origin,
            self.project_id,
        )
        return ctx

    def _try_local_hint(
        self,
        hint: str,
        *,
        start_line: int | None,
        end_line: int | None,
    ) -> AutoFixSourceContext | None:
        """Handle hints without a /codebase/ marker via direct disk lookup."""
        path = Path(hint)
        if path.is_absolute() and path.is_file():
            content = _safe_read(path)
            if content is not None:
                inner = path.name
                repo = "local"
                ctx = self._build_context(
                    repo_full_name=repo,
                    path_inside_repo=inner,
                    normalized_finding_path=hint,
                    content=content,
                    origin="local_fallback",
                    start_line=start_line,
                    end_line=end_line,
                    debug={"local_absolute": str(path)},
                )
                # Preserve the original disk path so callers can pass it to
                # disk-access code (codemod, git stage, etc.) unchanged.
                ctx.disk_path = path
                return ctx
        return None

    def _try_vfs(
        self, repo_full_name: str, path_inside_repo: str
    ) -> tuple[str | None, str, str | None]:
        """Try to read via the registered VFS context.

        Returns ``(content, origin, error_message)``.  ``origin`` is ``'vfs'``
        on success.  On failure ``content`` is ``None`` and ``error_message``
        describes why.
        """
        from project_analysis.vfs_tools import _get_context

        context = _get_context(self.project_id)
        if context is None:
            return None, "vfs", "no_vfs_context"

        session = context.get_session(repo_full_name)
        if session is None:
            return None, "vfs", f"repo_not_in_context:{repo_full_name}"

        from services.vcs_content_service import get_vcs_content_service

        try:
            content = _run_async(get_vcs_content_service().read_file(session, path_inside_repo))
            return content, "vfs", None
        except FileNotFoundError as exc:
            return None, "vfs", f"file_not_found:{exc}"
        except Exception as exc:
            logger.debug(
                "AutoFixSourceReader VFS read error %s/%s project_id=%s: %s",
                repo_full_name,
                path_inside_repo,
                self.project_id,
                exc,
            )
            return None, "vfs", f"vfs_error:{type(exc).__name__}:{exc}"

    def _try_local_materialized(
        self, repo_full_name: str, path_inside_repo: str
    ) -> tuple[str | None, Path | None]:
        """Try the canonical on-disk workspace path written by the materializer."""
        from project_analysis.Auto.vfs_source_materializer import workspace_path_for_repo_file

        candidate = workspace_path_for_repo_file(
            self.project_id,
            repo_full_name,
            path_inside_repo,
            org_id=self.org_id,
        )
        if candidate.is_file():
            content = _safe_read(candidate)
            return content, candidate
        return None, None

    @staticmethod
    def _build_context(
        *,
        repo_full_name: str,
        path_inside_repo: str,
        normalized_finding_path: str,
        content: str,
        origin: str,
        start_line: int | None,
        end_line: int | None,
        debug: dict[str, Any],
    ) -> AutoFixSourceContext:
        _filename = Path(path_inside_repo).name
        language = _language_from_filename(_filename)
        snippet = _extract_snippet(content, start_line, end_line)
        return AutoFixSourceContext(
            repo_full_name=repo_full_name,
            path_inside_repo=path_inside_repo,
            normalized_finding_path=normalized_finding_path,
            source_text=content,
            language=language,
            start_line=start_line,
            end_line=end_line,
            snippet=snippet,
            source_origin=origin,
            debug_metadata=debug,
        )


# ---------------------------------------------------------------------------
# Async runner (mirrors vfs_source_materializer._run_async)
# ---------------------------------------------------------------------------

def _run_async(coro: Any) -> Any:
    """Run an async coroutine from sync code, regardless of event loop state."""
    import asyncio

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    if loop.is_running():
        import concurrent.futures

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
    return loop.run_until_complete(coro)


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

def _safe_read(path: Path) -> str | None:
    """Read a file safely; return None on any OS error."""
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None
