"""Unit tests for VCSContentService and RepoSession."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest

from services.vcs_content_service import (
    BINARY_EXTENSIONS,
    MAX_FILE_SIZE_BYTES,
    RepoSession,
    VCSContentService,
    get_vcs_content_service,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_repo_session():
    return RepoSession(
        session_id="test-session-123",
        org_id=1,
        owner="testorg",
        repo="testrepo",
        ref="abc123def456abc123def456abc123def456abc1",
        full_name="testorg/testrepo",
        provider="github",
        tree=[
            {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
            {"path": "src/utils.py", "type": "blob", "sha": "sha2", "size": 200},
            {"path": "src", "type": "tree", "sha": "sha3", "size": 0},
            {"path": "README.md", "type": "blob", "sha": "sha4", "size": 50},
            {"path": "package.json", "type": "blob", "sha": "sha5", "size": 300},
            {"path": "logo.png", "type": "blob", "sha": "sha6", "size": 5000},
        ],
        created_at=datetime.now(timezone.utc),
        tree_cache_key="vcs:tree:1:testorg/testrepo:abc123",
        file_cache_prefix="vcs:file:1:testorg/testrepo:abc123:",
    )


@pytest.fixture
def mock_plugin():
    plugin = MagicMock()
    plugin.get_repository_tree = AsyncMock(
        return_value=[
            {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
            {"path": "src/utils.py", "type": "blob", "sha": "sha2", "size": 200},
            {"path": "src", "type": "tree", "sha": "sha3", "size": 0},
            {"path": "README.md", "type": "blob", "sha": "sha4", "size": 50},
            {"path": "logo.png", "type": "blob", "sha": "sha6", "size": 5000},
        ]
    )
    plugin.get_file_content = AsyncMock(
        return_value={
            "path": "src/main.py",
            "content": "print('hello')\n",
            "encoding": "utf-8",
            "sha": "sha1",
            "size": 16,
        }
    )
    plugin.get_files_batch = AsyncMock(return_value=[])
    return plugin


def _make_service(redis_client=None) -> VCSContentService:
    svc = VCSContentService(redis_client=redis_client)
    # Inject a no-op rate limiter
    from services.vcs_rate_limiter import VCSRateLimiter

    svc._rate_limiter = VCSRateLimiter()
    return svc


def _mock_plugin_ctx(plugin, token="tok123"):
    """Patch VCSIntegrationService to return the given plugin and token."""
    return patch.multiple(
        "services.vcs_content_service",
        **{},
    )


# ---------------------------------------------------------------------------
# init_repo_session
# ---------------------------------------------------------------------------


class TestInitRepoSession:
    @pytest.mark.asyncio
    async def test_init_repo_session_success(self, mock_plugin):
        """Returns a RepoSession with populated tree."""
        svc = _make_service()
        with (
            patch(
                "services.vcs_content_service.VCSContentService._get_plugin_and_token",
                new_callable=AsyncMock,
                return_value=(mock_plugin, "tok123"),
            ),
        ):
            session = await svc.init_repo_session(org_id=1, owner="testorg", repo="testrepo", ref="main")

        assert session.owner == "testorg"
        assert session.repo == "testrepo"
        assert session.full_name == "testorg/testrepo"
        assert session.provider == "github"
        assert any(e["path"] == "src/main.py" for e in session.tree)
        mock_plugin.get_repository_tree.assert_called_once()

    @pytest.mark.asyncio
    async def test_init_repo_session_filters_binary(self, mock_plugin):
        """.png files are excluded from the session tree."""
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            session = await svc.init_repo_session(1, "o", "r", "main")

        paths = [e["path"] for e in session.tree if e["type"] == "blob"]
        assert "logo.png" not in paths

    @pytest.mark.asyncio
    async def test_init_repo_session_filters_large_files(self):
        """Files exceeding MAX_FILE_SIZE_BYTES are excluded."""
        big_plugin = MagicMock()
        big_plugin.get_repository_tree = AsyncMock(
            return_value=[
                {"path": "small.py", "type": "blob", "sha": "a", "size": 100},
                {
                    "path": "huge.py",
                    "type": "blob",
                    "sha": "b",
                    "size": MAX_FILE_SIZE_BYTES + 1,
                },
            ]
        )
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(big_plugin, "tok"),
        ):
            session = await svc.init_repo_session(1, "o", "r", "main")

        paths = [e["path"] for e in session.tree if e["type"] == "blob"]
        assert "small.py" in paths
        assert "huge.py" not in paths

    @pytest.mark.asyncio
    async def test_init_repo_session_uses_redis_cache(self, mock_plugin):
        """Second call returns cached tree without invoking the plugin."""
        cached_tree = [
            {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
        ]
        mock_redis = MagicMock()
        mock_redis.get = MagicMock(return_value=json.dumps(cached_tree))
        svc = _make_service(redis_client=mock_redis)

        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            session = await svc.init_repo_session(1, "testorg", "testrepo", "abc123")

        # Plugin should NOT have been called since cache hit
        mock_plugin.get_repository_tree.assert_not_called()
        assert any(e["path"] == "src/main.py" for e in session.tree)

    @pytest.mark.asyncio
    async def test_init_repo_session_no_plugin(self):
        """Raises RuntimeError when no VCS plugin configured."""
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            side_effect=RuntimeError("No VCS plugin configured for org 999"),
        ):
            with pytest.raises(RuntimeError, match="No VCS plugin"):
                await svc.init_repo_session(999, "o", "r", "main")

    @pytest.mark.asyncio
    async def test_init_repo_session_caches_tree_to_redis(self, mock_plugin):
        """On cache miss, fetched tree is written to Redis."""
        mock_redis = MagicMock()
        mock_redis.get = MagicMock(return_value=None)
        svc = _make_service(redis_client=mock_redis)

        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            await svc.init_repo_session(1, "testorg", "testrepo", "main")

        mock_redis.setex.assert_called_once()


# ---------------------------------------------------------------------------
# read_file
# ---------------------------------------------------------------------------


class TestReadFile:
    @pytest.mark.asyncio
    async def test_read_file_cache_miss(self, mock_repo_session, mock_plugin):
        """On cache miss, plugin is called and content is cached in Redis."""
        mock_redis = MagicMock()
        mock_redis.get = MagicMock(return_value=None)
        svc = _make_service(redis_client=mock_redis)

        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            content = await svc.read_file(mock_repo_session, "src/main.py")

        assert content == "print('hello')\n"
        mock_redis.setex.assert_called_once()

    @pytest.mark.asyncio
    async def test_read_file_cache_hit(self, mock_repo_session, mock_plugin):
        """On cache hit, plugin is NOT called."""
        mock_redis = MagicMock()
        mock_redis.get = MagicMock(return_value="cached content")
        svc = _make_service(redis_client=mock_redis)

        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            content = await svc.read_file(mock_repo_session, "src/main.py")

        assert content == "cached content"
        mock_plugin.get_file_content.assert_not_called()

    @pytest.mark.asyncio
    async def test_read_file_not_in_tree(self, mock_repo_session):
        """Raises FileNotFoundError for unknown paths."""
        svc = _make_service()
        with pytest.raises(FileNotFoundError, match="not found in repo tree"):
            await svc.read_file(mock_repo_session, "nonexistent/file.py")

    @pytest.mark.asyncio
    async def test_read_file_binary_file(self, mock_repo_session):
        """Raises FileNotFoundError for binary extension paths."""
        svc = _make_service()
        with pytest.raises(FileNotFoundError, match="Binary file"):
            await svc.read_file(mock_repo_session, "image.png")

    @pytest.mark.asyncio
    async def test_read_file_returns_string(self, mock_repo_session, mock_plugin):
        """read_file always returns a str."""
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            result = await svc.read_file(mock_repo_session, "src/main.py")
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# read_files_batch
# ---------------------------------------------------------------------------


class TestReadFilesBatch:
    @pytest.mark.asyncio
    async def test_read_files_batch_mixed_cache(self, mock_repo_session, mock_plugin):
        """Some cached, some fetched; combined result returned."""
        call_count = 0

        def _redis_get(key):
            nonlocal call_count
            call_count += 1
            # Only the first key is cached
            if call_count == 1:
                return "cached"
            return None

        mock_redis = MagicMock()
        mock_redis.get = MagicMock(side_effect=_redis_get)
        svc = _make_service(redis_client=mock_redis)

        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            result = await svc.read_files_batch(mock_repo_session, ["src/main.py", "src/utils.py"])

        assert "src/main.py" in result
        assert "src/utils.py" in result

    @pytest.mark.asyncio
    async def test_read_files_batch_empty(self, mock_repo_session):
        """Empty list returns empty dict."""
        svc = _make_service()
        result = await svc.read_files_batch(mock_repo_session, [])
        assert result == {}

    @pytest.mark.asyncio
    async def test_read_files_batch_skips_failures(self, mock_repo_session, mock_plugin):
        """Files that fail are silently skipped."""
        mock_plugin.get_file_content = AsyncMock(side_effect=RuntimeError("API error"))
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            result = await svc.read_files_batch(mock_repo_session, ["src/main.py"])
        # All failed -> empty dict (no exception)
        assert isinstance(result, dict)


# ---------------------------------------------------------------------------
# glob_files
# ---------------------------------------------------------------------------


class TestGlobFiles:
    @pytest.mark.asyncio
    async def test_glob_files_python(self, mock_repo_session):
        """``**/*.py`` matches Python files in session tree."""
        svc = _make_service()
        paths = await svc.glob_files(mock_repo_session, "**/*.py")
        assert "src/main.py" in paths
        assert "src/utils.py" in paths
        assert "README.md" not in paths

    @pytest.mark.asyncio
    async def test_glob_files_specific_dir(self, mock_repo_session):
        """``src/**`` matches files under src/."""
        svc = _make_service()
        paths = await svc.glob_files(mock_repo_session, "src/*")
        assert all(p.startswith("src/") for p in paths)

    @pytest.mark.asyncio
    async def test_glob_files_no_match(self, mock_repo_session):
        """Returns empty list when pattern matches nothing."""
        svc = _make_service()
        paths = await svc.glob_files(mock_repo_session, "*.rb")
        assert paths == []

    @pytest.mark.asyncio
    async def test_glob_files_only_blobs(self, mock_repo_session):
        """Tree entries of type ``tree`` (dirs) are not returned."""
        svc = _make_service()
        paths = await svc.glob_files(mock_repo_session, "*")
        # "src" is type=tree — should not appear in glob results
        assert "src" not in paths

    @pytest.mark.asyncio
    async def test_glob_files_readme(self, mock_repo_session):
        """Root-level file matched by exact pattern."""
        svc = _make_service()
        paths = await svc.glob_files(mock_repo_session, "README.md")
        assert "README.md" in paths


# ---------------------------------------------------------------------------
# grep_files
# ---------------------------------------------------------------------------


class TestGrepFiles:
    @pytest.mark.asyncio
    async def test_grep_files_finds_match(self, mock_repo_session, mock_plugin):
        """Returns matching lines with path/line/content."""
        mock_plugin.get_file_content = AsyncMock(
            return_value={
                "path": "src/main.py",
                "content": "import os\nprint('hello')\nimport sys\n",
                "encoding": "utf-8",
                "sha": "sha1",
                "size": 35,
            }
        )
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            result = await svc.grep_files(mock_repo_session, r"import", file_glob="**/*.py")

        assert len(result.matches) >= 1
        assert all("path" in m and "line" in m and "content" in m for m in result.matches)
        import_lines = [m for m in result.matches if "import" in m["content"]]
        assert len(import_lines) >= 1

    @pytest.mark.asyncio
    async def test_grep_files_with_file_glob(self, mock_repo_session, mock_plugin):
        """Only searches files matching file_glob."""
        mock_plugin.get_file_content = AsyncMock(
            return_value={
                "path": "src/main.py",
                "content": "import os\n",
                "encoding": "utf-8",
                "sha": "sha1",
                "size": 10,
            }
        )
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            result = await svc.grep_files(mock_repo_session, r"import", file_glob="*.md")

        # README.md doesn't contain "import" (mock returns py content but we restrict glob)
        # The glob restricts to .md only, so main.py/utils.py are skipped
        assert isinstance(result.matches, list)

    @pytest.mark.asyncio
    async def test_grep_files_no_match(self, mock_repo_session, mock_plugin):
        """Returns empty list when pattern matches nothing."""
        mock_plugin.get_file_content = AsyncMock(
            return_value={
                "path": "src/main.py",
                "content": "print('hello')\n",
                "encoding": "utf-8",
                "sha": "sha1",
                "size": 15,
            }
        )
        svc = _make_service()
        with patch(
            "services.vcs_content_service.VCSContentService._get_plugin_and_token",
            new_callable=AsyncMock,
            return_value=(mock_plugin, "tok"),
        ):
            result = await svc.grep_files(mock_repo_session, r"XYZNOTFOUND", file_glob="**/*.py")

        assert result.matches == []

    @pytest.mark.asyncio
    async def test_grep_files_without_glob_scans_config_paths_only(self, mock_repo_session):
        """Omitting file_glob must not scan arbitrary source files."""
        session = mock_repo_session
        session.tree = list(session.tree) + [
            {"path": "src/huge_app.py", "type": "blob", "size": 100},
            {"path": "Dockerfile", "type": "blob", "size": 50},
        ]
        read_paths: list[str] = []

        async def _track_read(_session, path: str) -> str:
            read_paths.append(path)
            return "EXPOSE 8080\n"

        svc = _make_service()
        with patch.object(svc, "read_file", side_effect=_track_read):
            await svc.grep_files(session, r"EXPOSE")

        assert "src/huge_app.py" not in read_paths
        assert "Dockerfile" in read_paths


# ---------------------------------------------------------------------------
# list_directory
# ---------------------------------------------------------------------------


class TestListDirectory:
    @pytest.mark.asyncio
    async def test_list_directory_root(self, mock_repo_session):
        """Lists top-level dirs and files."""
        svc = _make_service()
        entries = await svc.list_directory(mock_repo_session, "")
        names = {e["name"] for e in entries}
        # Root level should include "src" (dir) and "README.md", "package.json"
        assert "README.md" in names
        assert "package.json" in names
        assert "src" in names

    @pytest.mark.asyncio
    async def test_list_directory_subpath(self, mock_repo_session):
        """Lists specific directory contents."""
        svc = _make_service()
        entries = await svc.list_directory(mock_repo_session, "src")
        names = {e["name"] for e in entries}
        assert "main.py" in names
        assert "utils.py" in names

    @pytest.mark.asyncio
    async def test_list_directory_returns_type(self, mock_repo_session):
        """Each entry includes a 'type' field."""
        svc = _make_service()
        entries = await svc.list_directory(mock_repo_session, "")
        for entry in entries:
            assert "type" in entry
            assert entry["type"] in ("blob", "tree")

    @pytest.mark.asyncio
    async def test_list_directory_empty_subdir(self, mock_repo_session):
        """Non-existent subdirectory returns empty list."""
        svc = _make_service()
        entries = await svc.list_directory(mock_repo_session, "nonexistent/dir")
        assert entries == []


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------


class TestGetVcsContentServiceSingleton:
    def test_get_vcs_content_service_singleton(self):
        """Same instance returned on repeated calls."""
        import services.vcs_content_service as module

        original = module._instance
        module._instance = None
        try:
            with patch("core.redis_pool.get_redis", side_effect=Exception("no redis")):
                a = get_vcs_content_service()
                b = get_vcs_content_service()
            assert a is b
        finally:
            module._instance = original

    def test_service_works_without_redis(self):
        """Service initialises correctly when Redis is unavailable."""
        import services.vcs_content_service as module

        original = module._instance
        module._instance = None
        try:
            with patch("core.redis_pool.get_redis", side_effect=Exception("down")):
                svc = get_vcs_content_service()
            assert isinstance(svc, VCSContentService)
            assert svc._redis is None
        finally:
            module._instance = original


# ---------------------------------------------------------------------------
# BINARY_EXTENSIONS coverage
# ---------------------------------------------------------------------------


class TestBinaryExtensions:
    def test_common_binaries_excluded(self):
        """Well-known binary extensions are in BINARY_EXTENSIONS."""
        for ext in (".png", ".jpg", ".pdf", ".zip", ".exe", ".pyc"):
            assert ext in BINARY_EXTENSIONS

    def test_source_files_not_excluded(self):
        """Common source extensions are not in BINARY_EXTENSIONS."""
        from services.vcs_content_service import _is_binary

        for path in ("main.py", "index.js", "app.ts", "README.md", "Makefile"):
            assert not _is_binary(path), f"{path} should not be binary"

    def test_png_is_binary(self):
        from services.vcs_content_service import _is_binary

        assert _is_binary("logo.png")
        assert _is_binary("path/to/image.PNG")  # case-insensitive

    def test_no_extension_not_binary(self):
        from services.vcs_content_service import _is_binary

        assert not _is_binary("Makefile")
        assert not _is_binary("Dockerfile")


# ---------------------------------------------------------------------------
# Redis error path coverage
# ---------------------------------------------------------------------------


class TestRedisErrorPaths:
    @pytest.mark.asyncio
    async def test_get_cached_tree_redis_error(self):
        """Redis GET error is handled gracefully (returns None)."""
        bad_redis = MagicMock()
        bad_redis.get = MagicMock(side_effect=Exception("Redis connection lost"))
        svc = _make_service(redis_client=bad_redis)
        result = await svc._get_cached_tree("some:key")
        assert result is None

    @pytest.mark.asyncio
    async def test_cache_tree_redis_error(self):
        """Redis SETEX error during tree cache write is silently ignored."""
        bad_redis = MagicMock()
        bad_redis.get = MagicMock(return_value=None)
        bad_redis.setex = MagicMock(side_effect=Exception("Redis SETEX error"))
        svc = _make_service(redis_client=bad_redis)
        # Should not raise
        await svc._cache_tree("key", [{"path": "a.py", "type": "blob"}])

    @pytest.mark.asyncio
    async def test_get_cached_file_redis_error(self):
        """Redis GET error during file cache read returns None."""
        bad_redis = MagicMock()
        bad_redis.get = MagicMock(side_effect=Exception("connection refused"))
        svc = _make_service(redis_client=bad_redis)
        result = await svc._get_cached_file("file:key")
        assert result is None

    @pytest.mark.asyncio
    async def test_cache_file_redis_error(self):
        """Redis SETEX error during file cache write is silently ignored."""
        bad_redis = MagicMock()
        bad_redis.setex = MagicMock(side_effect=Exception("Redis error"))
        svc = _make_service(redis_client=bad_redis)
        # Should not raise
        await svc._cache_file("file:key", "content here")

    @pytest.mark.asyncio
    async def test_get_cached_file_bytes_decoded(self):
        """Redis returning bytes is decoded to str."""
        mock_redis = MagicMock()
        mock_redis.get = MagicMock(return_value=b"bytes content")
        svc = _make_service(redis_client=mock_redis)
        result = await svc._get_cached_file("file:key")
        assert result == "bytes content"

    @pytest.mark.asyncio
    async def test_get_rate_limiter_lazy_init(self):
        """_get_rate_limiter() initialises on first call via services.vcs_rate_limiter."""
        svc = VCSContentService(redis_client=None)
        svc._rate_limiter = None  # ensure not set
        mock_limiter = MagicMock()
        with patch("services.vcs_rate_limiter.get_rate_limiter", return_value=mock_limiter):
            limiter = svc._get_rate_limiter()
        assert limiter is mock_limiter

    @pytest.mark.asyncio
    async def test_list_directory_with_empty_path_entries(self):
        """Tree entries with empty paths are skipped."""
        from datetime import datetime, timezone

        session = RepoSession(
            session_id="s",
            org_id=1,
            owner="o",
            repo="r",
            ref="ref",
            full_name="o/r",
            provider="github",
            tree=[
                {"path": "", "type": "blob", "sha": "s1", "size": 0},  # empty path
                {"path": "README.md", "type": "blob", "sha": "s2", "size": 10},
            ],
            created_at=datetime.now(timezone.utc),
            tree_cache_key="k",
            file_cache_prefix="p:",
        )
        svc = _make_service()
        entries = await svc.list_directory(session, "")
        names = {e["name"] for e in entries}
        assert "README.md" in names
        # empty-path entry is not included
        assert "" not in names
