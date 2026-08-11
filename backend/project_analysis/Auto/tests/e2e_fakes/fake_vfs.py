"""Fake VFS context for E2E AutoFix tests.

Serves source content from an in-memory dict, records read calls for
deduplication assertions, and can inject errors on demand.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock


class _ReadSpy:
    """Tracks read_file and read_files_batch calls."""

    def __init__(self) -> None:
        self.single_calls: list[str] = []
        self.batch_calls: list[list[str]] = []

    @property
    def total_files_read(self) -> int:
        total = len(self.single_calls)
        for batch in self.batch_calls:
            total += len(batch)
        return total

    @property
    def total_read_calls(self) -> int:
        return len(self.single_calls) + len(self.batch_calls)


class _FakeSession:
    """Thin session-like object that records the repo name for path disambiguation."""

    def __init__(self, repo_full_name: str) -> None:
        self.repo_full_name = repo_full_name


def _normalize(path: str) -> str:
    return path.replace("\\", "/")


class FakeVFSContext:
    """Dict-backed VFS context usable in place of a real VCSContentService.

    File map keys:
      "owner/repo/codebase/src/auth.py"  (repo-qualified codebase path)
    OR
      "src/auth.py"                        (inner path, unambiguous when only one repo)

    The VCS service is called by the engine with:
      read_file(session, inner_path)         # inner_path = "src/auth.py"
      read_files_batch(session, [inner_paths])

    The session object carries the repo_full_name for multi-repo disambiguation.

    Usage:
        vfs = FakeVFSContext({"owner/repo/codebase/src/auth.py": "..."})
        ctx_p = patch("project_analysis.vfs_tools._get_context", return_value=vfs.context)
        svc_p = patch("services.vcs_content_service.get_vcs_content_service",
                       return_value=vfs.service)
        with ctx_p, svc_p:
            ...
    """

    def __init__(
        self,
        file_map: dict[str, str],
        *,
        fail_paths: set[str] | None = None,
        permission_denied_paths: set[str] | None = None,
    ) -> None:
        # Normalize all keys
        self._files: dict[str, str] = {_normalize(k): v for k, v in file_map.items()}
        self._fail_paths: set[str] = {_normalize(p) for p in (fail_paths or set())}
        self._permission_denied_paths: set[str] = {
            _normalize(p) for p in (permission_denied_paths or set())
        }
        self.spy = _ReadSpy()
        self.context = self._build_context()
        self.service = self._build_service()

    def _build_context(self) -> MagicMock:
        ctx = MagicMock()

        def _get_session(repo_full_name: str):
            return _FakeSession(repo_full_name)

        ctx.get_session.side_effect = _get_session
        return ctx

    def _resolve(self, repo_full_name: str, inner_path: str) -> str | None:
        """Resolve repo + inner_path to file content, with fallbacks."""
        inner_norm = _normalize(inner_path)

        # Check fail/permission lists by full path
        full = f"{repo_full_name}/codebase/{inner_norm}"
        if full in self._fail_paths or inner_norm in self._fail_paths:
            return None  # caller interprets as FileNotFoundError
        if full in self._permission_denied_paths or inner_norm in self._permission_denied_paths:
            raise PermissionError(f"access denied: {full}")

        # 1. Exact match: "repo/codebase/inner"
        if full in self._files:
            return self._files[full]

        # 2. Exact inner path match (single-repo maps)
        if inner_norm in self._files:
            return self._files[inner_norm]

        # 3. Suffix match prioritising the correct repo
        for k, v in self._files.items():
            if k.startswith(repo_full_name + "/") and k.endswith("/" + inner_norm):
                return v

        # 4. Any key that ends with the inner path (fallback, may be wrong repo)
        for k, v in self._files.items():
            if k.endswith("/" + inner_norm) or k == inner_norm:
                return v

        return None  # not found

    def _build_service(self) -> MagicMock:
        svc = MagicMock()

        async def _read_file(session: Any, path: str) -> str:
            self.spy.single_calls.append(path)
            repo = getattr(session, "repo_full_name", "")
            content = self._resolve(repo, path)
            if content is None:
                raise FileNotFoundError(f"FakeVFS: not found repo={repo!r} path={path!r}")
            return content

        async def _read_batch(session: Any, paths: list[str]) -> dict[str, str]:
            self.spy.batch_calls.append(list(paths))
            repo = getattr(session, "repo_full_name", "")
            result: dict[str, str] = {}
            for p in paths:
                try:
                    content = self._resolve(repo, p)
                    if content is not None:
                        result[p] = content
                except PermissionError:
                    pass
            return result

        svc.read_file = AsyncMock(side_effect=_read_file)
        svc.read_files_batch = AsyncMock(side_effect=_read_batch)
        return svc

    def add_file(self, path: str, content: str) -> None:
        self._files[_normalize(path)] = content

    def assert_batch_deduped(self, max_batch_calls: int = 1) -> None:
        """Assert VFS batch reads are deduplicated (no N+1)."""
        actual = len(self.spy.batch_calls)
        assert actual <= max_batch_calls, (
            f"Expected at most {max_batch_calls} batch read call(s), "
            f"got {actual}. Batch calls: {self.spy.batch_calls}"
        )
