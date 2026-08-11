"""Unit tests for services.github_service — mocks httpx to avoid real network calls."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.github_service import GitHubService

# ── helpers ───────────────────────────────────────────────────────────


def _mock_response(status_code: int, json_data=None, headers=None, text=""):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.json.return_value = json_data or {}
    resp.headers = headers or {}
    resp.text = text
    resp.reason_phrase = "OK" if status_code == 200 else "Error"
    resp.links = {}
    return resp


# ── get_token_from_request ────────────────────────────────────────────


class TestGetTokenFromRequest:
    def test_returns_token_when_present(self):
        req = MagicMock()
        req.session = {"gh_access_token": "  ghp_abc123  "}
        token = GitHubService.get_token_from_request(req)
        assert token == "ghp_abc123"

    def test_returns_none_when_missing(self):
        req = MagicMock()
        req.session = {}
        token = GitHubService.get_token_from_request(req)
        assert token is None

    def test_returns_none_for_empty_string(self):
        req = MagicMock()
        req.session = {"gh_access_token": "   "}
        token = GitHubService.get_token_from_request(req)
        assert token is None

    def test_returns_none_for_non_string(self):
        req = MagicMock()
        req.session = {"gh_access_token": 12345}
        token = GitHubService.get_token_from_request(req)
        assert token is None


# ── verify_token ──────────────────────────────────────────────────────


class TestVerifyToken:
    @pytest.mark.asyncio
    async def test_missing_token_returns_error(self):
        result = await GitHubService.verify_token("")
        assert result["ok"] is False
        assert result["error"] == "missing"
        assert result["login"] is None

    @pytest.mark.asyncio
    async def test_successful_verification(self):
        mock_resp = _mock_response(
            200,
            json_data={"login": "alice", "id": 42},
            headers={"X-OAuth-Scopes": "repo,user"},
        )
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            result = await GitHubService.verify_token("ghp_valid")

        assert result["ok"] is True
        assert result["login"] == "alice"
        assert result["id"] == 42
        assert "repo" in result["scopes"]

    @pytest.mark.asyncio
    async def test_non_200_returns_error(self):
        mock_resp = _mock_response(401, text="Unauthorized")
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            result = await GitHubService.verify_token("ghp_bad")

        assert result["ok"] is False
        assert result["login"] is None


# ── list_user_repos ───────────────────────────────────────────────────


class TestListUserRepos:
    @pytest.mark.asyncio
    async def test_returns_repos_list(self):
        raw_repos = [
            {
                "id": 1,
                "name": "my-repo",
                "full_name": "alice/my-repo",
                "private": False,
                "default_branch": "main",
                "html_url": "https://github.com/alice/my-repo",
            }
        ]
        mock_resp = _mock_response(200, json_data=raw_repos)
        mock_resp.raise_for_status = MagicMock()
        mock_resp.links = {}

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            repos = await GitHubService.list_user_repos("ghp_token")

        assert len(repos) == 1
        assert repos[0]["name"] == "my-repo"
        assert repos[0]["full_name"] == "alice/my-repo"

    @pytest.mark.asyncio
    async def test_returns_empty_list(self):
        mock_resp = _mock_response(200, json_data=[])
        mock_resp.raise_for_status = MagicMock()
        mock_resp.links = {}

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            repos = await GitHubService.list_user_repos("ghp_token")

        assert repos == []


# ── list_repo_branches ────────────────────────────────────────────────


class TestListRepoBranches:
    @pytest.mark.asyncio
    async def test_returns_branches(self):
        raw = [
            {
                "name": "main",
                "protected": True,
                "commit": {"sha": "abc123"},
            }
        ]
        mock_resp = _mock_response(200, json_data=raw)
        mock_resp.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            branches = await GitHubService.list_repo_branches("alice", "repo", "token")

        assert len(branches) == 1
        assert branches[0]["name"] == "main"
        assert branches[0]["protected"] is True
        assert branches[0]["commit"] == "abc123"


# ── list_repo_pulls ───────────────────────────────────────────────────


class TestListRepoPulls:
    @pytest.mark.asyncio
    async def test_returns_pull_requests(self):
        raw = [
            {
                "number": 7,
                "title": "Fix bug",
                "state": "open",
                "user": {"login": "bob"},
                "html_url": "https://github.com/alice/repo/pull/7",
            }
        ]
        mock_resp = _mock_response(200, json_data=raw)
        mock_resp.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            pulls = await GitHubService.list_repo_pulls("alice", "repo", "token")

        assert len(pulls) == 1
        assert pulls[0]["number"] == 7
        assert pulls[0]["author"] == "bob"

    @pytest.mark.asyncio
    async def test_with_base_filter(self):
        mock_resp = _mock_response(200, json_data=[])
        mock_resp.raise_for_status = MagicMock()

        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=mock_resp)

        with patch("services.github_service.httpx.AsyncClient") as cls:
            cls.return_value.__aenter__ = AsyncMock(return_value=mock_client)
            cls.return_value.__aexit__ = AsyncMock(return_value=False)
            pulls = await GitHubService.list_repo_pulls("alice", "repo", "token", base="main")

        assert pulls == []
        called_url = mock_client.get.call_args[0][0]
        assert "base=main" in called_url
