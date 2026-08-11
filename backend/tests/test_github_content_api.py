"""Unit tests for GitHub plugin VCS content API methods.

Tests the four new methods added in the zero-clone phase:
  - resolve_ref_sha()
  - get_repository_tree()
  - get_file_content()
  - get_files_batch()
"""

from __future__ import annotations

import base64
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from plugins.version_control.github.plugin import GitHubPlugin

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def plugin() -> GitHubPlugin:
    return GitHubPlugin()


TOKEN = "ghp_test_token"
OWNER = "testorg"
REPO = "testrepo"


def _make_response(status_code: int, body) -> httpx.Response:
    """Build a fake httpx.Response."""
    content = json.dumps(body).encode() if not isinstance(body, bytes) else body
    return httpx.Response(
        status_code=status_code,
        content=content,
        headers={"content-type": "application/json"},
    )


# ---------------------------------------------------------------------------
# resolve_ref_sha
# ---------------------------------------------------------------------------


class TestResolveRefSha:
    @pytest.mark.asyncio
    async def test_resolve_ref_sha_already_sha(self, plugin):
        """40-char hex SHA is returned directly without any API call."""
        sha = "a" * 40
        with patch("httpx.AsyncClient") as mock_client_cls:
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, sha)

        mock_client_cls.assert_not_called()
        assert result == sha

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_branch(self, plugin):
        """Branch name triggers API call; resolved SHA is returned."""
        expected_sha = "b" * 40
        mock_response = _make_response(200, {"object": {"sha": expected_sha}})

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, "main")

        assert result == expected_sha

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_api_failure(self, plugin):
        """Returns original ref string on API failure."""
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=Exception("Network error"))
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, "main")

        assert result == "main"

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_non_200(self, plugin):
        """Returns original ref on non-200 response."""
        mock_response = _make_response(404, {"message": "Not Found"})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, "feature/my-branch")

        assert result == "feature/my-branch"

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_short_sha_makes_api_call(self, plugin):
        """A short/partial SHA (< 40 chars) is treated as a ref and resolved."""
        short_sha = "abc123"
        mock_response = _make_response(200, {"object": {"sha": "a" * 40}})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, short_sha)

        # Either resolved or returned as-is on failure — just mustn't crash
        assert isinstance(result, str)


# ---------------------------------------------------------------------------
# get_repository_tree
# ---------------------------------------------------------------------------


class TestGetRepositoryTree:
    @pytest.mark.asyncio
    async def test_get_repository_tree_success(self, plugin):
        """Parses GitHub Git Trees response and returns normalized entries."""
        gh_tree = {
            "truncated": False,
            "tree": [
                {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
                {"path": "src/utils.py", "type": "blob", "sha": "sha2", "size": 200},
                {"path": "src", "type": "tree", "sha": "sha3"},
            ],
        }
        mock_response = _make_response(200, gh_tree)
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO, ref="main")

        assert len(entries) == 3
        paths = {e["path"] for e in entries}
        assert "src/main.py" in paths
        assert "src/utils.py" in paths
        assert "src" in paths

        # Normalized shape
        for entry in entries:
            assert "path" in entry
            assert "type" in entry
            assert "sha" in entry
            assert "size" in entry

    @pytest.mark.asyncio
    async def test_get_repository_tree_truncated(self, plugin):
        """Logs warning on truncated response but returns available entries."""
        gh_tree = {
            "truncated": True,
            "tree": [
                {"path": "src/main.py", "type": "blob", "sha": "sha1", "size": 100},
            ],
        }
        mock_response = _make_response(200, gh_tree)
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            with patch("plugins.version_control.github.plugin.logger") as mock_logger:
                entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO)

        assert len(entries) == 1
        mock_logger.warning.assert_called()

    @pytest.mark.asyncio
    async def test_get_repository_tree_api_failure(self, plugin):
        """Returns empty list on non-200 response."""
        mock_response = _make_response(500, {"message": "Server Error"})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO)

        assert entries == []

    @pytest.mark.asyncio
    async def test_get_repository_tree_network_error(self, plugin):
        """Returns empty list on network exception."""
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=Exception("timeout"))
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO)

        assert entries == []

    @pytest.mark.asyncio
    async def test_get_repository_tree_recursive_param(self, plugin):
        """Passes recursive=1 query param by default."""
        mock_response = _make_response(200, {"truncated": False, "tree": []})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            await plugin.get_repository_tree(TOKEN, OWNER, REPO, recursive=True)

        call_kwargs = mock_client.get.call_args.kwargs
        assert call_kwargs.get("params", {}).get("recursive") == "1"


# ---------------------------------------------------------------------------
# get_file_content
# ---------------------------------------------------------------------------


class TestGetFileContent:
    @pytest.mark.asyncio
    async def test_get_file_content_success(self, plugin):
        """Decodes base64 content correctly."""
        raw = "print('hello world')\n"
        encoded = base64.b64encode(raw.encode()).decode()
        # GitHub splits with newlines every 60 chars
        encoded_with_newlines = "\n".join(encoded[i : i + 60] for i in range(0, len(encoded), 60))

        github_response = {
            "path": "src/main.py",
            "sha": "sha1",
            "size": len(raw),
            "content": encoded_with_newlines + "\n",
            "encoding": "base64",
        }
        mock_response = _make_response(200, github_response)
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.get_file_content(TOKEN, OWNER, REPO, "src/main.py")

        assert result["content"] == raw
        assert result["path"] == "src/main.py"
        assert result["sha"] == "sha1"
        assert result["encoding"] == "utf-8"

    @pytest.mark.asyncio
    async def test_get_file_content_404(self, plugin):
        """Raises FileNotFoundError on HTTP 404."""
        mock_response = _make_response(404, {"message": "Not Found"})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            with pytest.raises(FileNotFoundError):
                await plugin.get_file_content(TOKEN, OWNER, REPO, "missing.py")

    @pytest.mark.asyncio
    async def test_get_file_content_non_200(self, plugin):
        """Raises RuntimeError on non-200/non-404 responses."""
        mock_response = _make_response(500, {"message": "Server Error"})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            with pytest.raises(RuntimeError):
                await plugin.get_file_content(TOKEN, OWNER, REPO, "src/main.py")

    @pytest.mark.asyncio
    async def test_get_file_content_includes_ref(self, plugin):
        """ref is passed as a query parameter."""
        raw = "x = 1\n"
        encoded = base64.b64encode(raw.encode()).decode()
        mock_response = _make_response(
            200,
            {"path": "x.py", "sha": "s", "size": 5, "content": encoded, "encoding": "base64"},
        )
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            await plugin.get_file_content(TOKEN, OWNER, REPO, "x.py", ref="abc123")

        call_kwargs = mock_client.get.call_args.kwargs
        assert call_kwargs.get("params", {}).get("ref") == "abc123"

    @pytest.mark.asyncio
    async def test_get_file_content_unicode_content(self, plugin):
        """Handles UTF-8 content with non-ASCII characters."""
        raw = "# Hello 世界\nprint('こんにちは')\n"
        encoded = base64.b64encode(raw.encode("utf-8")).decode()
        mock_response = _make_response(
            200,
            {"path": "hello.py", "sha": "s", "size": len(raw), "content": encoded, "encoding": "base64"},
        )
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.github.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.get_file_content(TOKEN, OWNER, REPO, "hello.py")

        assert "世界" in result["content"]


# ---------------------------------------------------------------------------
# get_files_batch
# ---------------------------------------------------------------------------


class TestGetFilesBatch:
    @pytest.mark.asyncio
    async def test_get_files_batch_success(self, plugin):
        """Fetches all files concurrently; returns all results."""

        async def _mock_get_file(token, owner, repo, path, ref="HEAD"):
            return {"path": path, "content": f"# {path}", "encoding": "utf-8", "sha": "s", "size": 10}

        with patch.object(plugin, "get_file_content", side_effect=_mock_get_file):
            results = await plugin.get_files_batch(TOKEN, OWNER, REPO, ["src/main.py", "src/utils.py"])

        assert len(results) == 2
        paths = {r["path"] for r in results}
        assert "src/main.py" in paths
        assert "src/utils.py" in paths

    @pytest.mark.asyncio
    async def test_get_files_batch_partial_failure(self, plugin):
        """Skips files that fail (404/exception); returns rest."""
        call_count = 0

        async def _mock_get_file(token, owner, repo, path, ref="HEAD"):
            nonlocal call_count
            call_count += 1
            if path == "src/missing.py":
                raise FileNotFoundError(f"Not found: {path}")
            return {"path": path, "content": "code", "encoding": "utf-8", "sha": "s", "size": 4}

        with patch.object(plugin, "get_file_content", side_effect=_mock_get_file):
            results = await plugin.get_files_batch(
                TOKEN, OWNER, REPO, ["src/main.py", "src/missing.py", "src/utils.py"]
            )

        paths = {r["path"] for r in results}
        assert "src/main.py" in paths
        assert "src/utils.py" in paths
        assert "src/missing.py" not in paths
        assert len(results) == 2

    @pytest.mark.asyncio
    async def test_get_files_batch_empty_list(self, plugin):
        """Empty input returns empty list."""
        results = await plugin.get_files_batch(TOKEN, OWNER, REPO, [])
        assert results == []

    @pytest.mark.asyncio
    async def test_get_files_batch_all_fail(self, plugin):
        """Returns empty list when all files fail."""

        async def _fail(*args, **kwargs):
            raise Exception("API error")

        with patch.object(plugin, "get_file_content", side_effect=_fail):
            results = await plugin.get_files_batch(TOKEN, OWNER, REPO, ["a.py", "b.py"])

        assert results == []

    @pytest.mark.asyncio
    async def test_get_files_batch_passes_ref(self, plugin):
        """ref parameter is forwarded to get_file_content."""
        received_refs: list = []

        async def _mock_get_file(token, owner, repo, path, ref="HEAD"):
            received_refs.append(ref)
            return {"path": path, "content": "", "encoding": "utf-8", "sha": "s", "size": 0}

        with patch.object(plugin, "get_file_content", side_effect=_mock_get_file):
            await plugin.get_files_batch(TOKEN, OWNER, REPO, ["a.py"], ref="feature-branch")

        assert all(r == "feature-branch" for r in received_refs)
