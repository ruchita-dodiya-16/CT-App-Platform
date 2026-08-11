"""Unit tests for Azure DevOps plugin VCS content API methods.

Tests the four new methods added in the zero-clone phase:
  - resolve_ref_sha()
  - get_repository_tree()
  - get_file_content()
  - get_files_batch()
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from plugins.version_control.azure_devops.plugin import AzureDevOpsPlugin

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def plugin() -> AzureDevOpsPlugin:
    return AzureDevOpsPlugin()


TOKEN = "ado_test_token"
OWNER = "myorg"
REPO = "MyProject/myrepo"  # ADO format: project/repo


def _make_httpx_response(status_code: int, body, content_type: str = "application/json") -> httpx.Response:
    """Build a fake httpx.Response."""
    if isinstance(body, str):
        content = body.encode()
    elif isinstance(body, bytes):
        content = body
    else:
        content = json.dumps(body).encode()
    return httpx.Response(
        status_code=status_code,
        content=content,
        headers={"content-type": content_type},
    )


# ---------------------------------------------------------------------------
# resolve_ref_sha
# ---------------------------------------------------------------------------


class TestResolveRefSha:
    @pytest.mark.asyncio
    async def test_resolve_ref_sha_already_sha(self, plugin):
        """Returns SHA directly without API call for 40-char hex."""
        sha = "c" * 40
        with patch("plugins.version_control.azure_devops.plugin._ado_get") as mock_get:
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, sha)
        mock_get.assert_not_called()
        assert result == sha

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_branch(self, plugin):
        """Branch name is resolved to SHA via ADO refs API."""
        expected_sha = "d" * 40
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            return_value={"value": [{"name": "refs/heads/main", "objectId": expected_sha}]},
        ):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, "main")
        assert result == expected_sha

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_api_failure(self, plugin):
        """Returns original ref on API exception."""
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            side_effect=Exception("API down"),
        ):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, "main")
        assert result == "main"

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_invalid_repo_format(self, plugin):
        """Returns ref unchanged when repo doesn't contain 'project/repo_name' slash."""
        result = await plugin.resolve_ref_sha(TOKEN, OWNER, "just-repo-no-slash", "main")
        assert result == "main"

    @pytest.mark.asyncio
    async def test_resolve_ref_sha_no_matching_ref(self, plugin):
        """Returns original ref when API returns no matching entries."""
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            return_value={"value": []},
        ):
            result = await plugin.resolve_ref_sha(TOKEN, OWNER, REPO, "nonexistent-branch")
        assert result == "nonexistent-branch"


# ---------------------------------------------------------------------------
# get_repository_tree
# ---------------------------------------------------------------------------


class TestGetRepositoryTree:
    @pytest.mark.asyncio
    async def test_get_repository_tree_success(self, plugin):
        """Parses ADO Items API response and returns normalized entries."""
        ado_response = {
            "value": [
                {
                    "path": "/src/main.py",
                    "gitObjectType": "blob",
                    "objectId": "sha1",
                    "contentMetadata": {"contentLength": 100},
                },
                {
                    "path": "/src/utils.py",
                    "gitObjectType": "blob",
                    "objectId": "sha2",
                    "contentMetadata": {"contentLength": 200},
                },
                {
                    "path": "/src",
                    "gitObjectType": "tree",
                    "objectId": "sha3",
                    "contentMetadata": {},
                },
            ]
        }
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            return_value=ado_response,
        ):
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
            assert not entry["path"].startswith("/")  # leading slash stripped

    @pytest.mark.asyncio
    async def test_get_repository_tree_api_failure(self, plugin):
        """Returns empty list on API exception."""
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            side_effect=RuntimeError("API error"),
        ):
            entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO)

        assert entries == []

    @pytest.mark.asyncio
    async def test_get_repository_tree_invalid_repo_format(self, plugin):
        """Returns empty list when repo format is invalid."""
        entries = await plugin.get_repository_tree(TOKEN, OWNER, "no-slash", ref="main")
        assert entries == []

    @pytest.mark.asyncio
    async def test_get_repository_tree_blob_types(self, plugin):
        """Blob items with various gitObjectType values are normalized to 'blob'."""
        ado_response = {
            "value": [
                {
                    "path": "/file.py",
                    "gitObjectType": "Blob",
                    "objectId": "s1",
                    "contentMetadata": {"contentLength": 10},
                },
                {
                    "path": "/main.py",
                    "gitObjectType": "file",
                    "objectId": "s2",
                    "contentMetadata": {"contentLength": 20},
                },
            ]
        }
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            return_value=ado_response,
        ):
            entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO)

        blob_entries = [e for e in entries if e["type"] == "blob"]
        assert len(blob_entries) == 2

    @pytest.mark.asyncio
    async def test_get_repository_tree_empty_response(self, plugin):
        """Returns empty list when ADO returns empty value array."""
        with patch(
            "plugins.version_control.azure_devops.plugin._ado_get",
            new_callable=AsyncMock,
            return_value={"value": []},
        ):
            entries = await plugin.get_repository_tree(TOKEN, OWNER, REPO)

        assert entries == []


# ---------------------------------------------------------------------------
# get_file_content
# ---------------------------------------------------------------------------


class TestGetFileContent:
    @pytest.mark.asyncio
    async def test_get_file_content_success(self, plugin):
        """Returns text content correctly."""
        file_content = "x = 42\nprint(x)\n"
        mock_response = _make_httpx_response(200, file_content, content_type="text/plain")
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.get_file_content(TOKEN, OWNER, REPO, "src/main.py")

        assert result["content"] == file_content
        assert result["path"] == "src/main.py"
        assert result["encoding"] == "utf-8"

    @pytest.mark.asyncio
    async def test_get_file_content_404(self, plugin):
        """Raises FileNotFoundError on HTTP 404."""
        mock_response = _make_httpx_response(404, {"message": "File not found"})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient", return_value=mock_client):
            with pytest.raises(FileNotFoundError):
                await plugin.get_file_content(TOKEN, OWNER, REPO, "missing.py")

    @pytest.mark.asyncio
    async def test_get_file_content_non_200(self, plugin):
        """Raises RuntimeError on non-200/non-404 response after all auth fallbacks."""
        mock_response = _make_httpx_response(500, {"message": "Server Error"})
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient", return_value=mock_client):
            with pytest.raises(RuntimeError):
                await plugin.get_file_content(TOKEN, OWNER, REPO, "src/main.py")

    @pytest.mark.asyncio
    async def test_get_file_content_invalid_repo_format(self, plugin):
        """Raises RuntimeError for invalid repo format."""
        with pytest.raises(RuntimeError, match="Invalid ADO repo format"):
            await plugin.get_file_content(TOKEN, OWNER, "no-slash", "file.py")

    @pytest.mark.asyncio
    async def test_get_file_content_returns_size(self, plugin):
        """size field reflects content byte length."""
        file_content = "a" * 100
        mock_response = _make_httpx_response(200, file_content, content_type="text/plain")
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_response)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)

        with patch("plugins.version_control.azure_devops.plugin.httpx.AsyncClient", return_value=mock_client):
            result = await plugin.get_file_content(TOKEN, OWNER, REPO, "large.py")

        assert result["size"] == 100


# ---------------------------------------------------------------------------
# get_files_batch
# ---------------------------------------------------------------------------


class TestGetFilesBatch:
    @pytest.mark.asyncio
    async def test_get_files_batch_concurrent(self, plugin):
        """Fetches files concurrently (semaphore of 5)."""
        fetched_concurrently: list[str] = []
        max_concurrent = 0
        in_flight_count = 0

        async def _mock_fetch(token, owner, repo, path, ref="HEAD"):
            nonlocal in_flight_count, max_concurrent
            in_flight_count += 1
            max_concurrent = max(max_concurrent, in_flight_count)
            import asyncio

            await asyncio.sleep(0.01)
            in_flight_count -= 1
            fetched_concurrently.append(path)
            return {"path": path, "content": f"# {path}", "encoding": "utf-8", "sha": "", "size": 5}

        with patch.object(plugin, "get_file_content", side_effect=_mock_fetch):
            results = await plugin.get_files_batch(TOKEN, OWNER, REPO, [f"file{i}.py" for i in range(10)])

        assert len(results) == 10
        assert max_concurrent <= 5  # semaphore(5) respected

    @pytest.mark.asyncio
    async def test_get_files_batch_partial_failure(self, plugin):
        """Skips files that fail; returns successful ones."""

        async def _mock_fetch(token, owner, repo, path, ref="HEAD"):
            if path == "bad.py":
                raise FileNotFoundError("not found")
            return {"path": path, "content": "ok", "encoding": "utf-8", "sha": "", "size": 2}

        with patch.object(plugin, "get_file_content", side_effect=_mock_fetch):
            results = await plugin.get_files_batch(TOKEN, OWNER, REPO, ["ok.py", "bad.py"])

        paths = {r["path"] for r in results}
        assert "ok.py" in paths
        assert "bad.py" not in paths

    @pytest.mark.asyncio
    async def test_get_files_batch_empty(self, plugin):
        """Empty path list returns empty result list."""
        results = await plugin.get_files_batch(TOKEN, OWNER, REPO, [])
        assert results == []

    @pytest.mark.asyncio
    async def test_get_files_batch_all_fail(self, plugin):
        """All failures returns empty list (no exception)."""

        async def _fail(*args, **kwargs):
            raise RuntimeError("error")

        with patch.object(plugin, "get_file_content", side_effect=_fail):
            results = await plugin.get_files_batch(TOKEN, OWNER, REPO, ["a.py", "b.py"])

        assert results == []

    @pytest.mark.asyncio
    async def test_get_files_batch_passes_ref(self, plugin):
        """ref parameter is forwarded to get_file_content for each file."""
        received_refs: list = []

        async def _mock_fetch(token, owner, repo, path, ref="HEAD"):
            received_refs.append(ref)
            return {"path": path, "content": "", "encoding": "utf-8", "sha": "", "size": 0}

        with patch.object(plugin, "get_file_content", side_effect=_mock_fetch):
            await plugin.get_files_batch(TOKEN, OWNER, REPO, ["x.py", "y.py"], ref="my-branch")

        assert all(r == "my-branch" for r in received_refs)

    @pytest.mark.asyncio
    async def test_get_files_batch_returns_list_shape(self, plugin):
        """Each result has the expected shape from get_file_content."""

        async def _mock_fetch(token, owner, repo, path, ref="HEAD"):
            return {"path": path, "content": "code", "encoding": "utf-8", "sha": "abc", "size": 4}

        with patch.object(plugin, "get_file_content", side_effect=_mock_fetch):
            results = await plugin.get_files_batch(TOKEN, OWNER, REPO, ["src/app.py"])

        assert len(results) == 1
        r = results[0]
        assert r["path"] == "src/app.py"
        assert r["content"] == "code"
        assert r["encoding"] == "utf-8"
        assert r["sha"] == "abc"
