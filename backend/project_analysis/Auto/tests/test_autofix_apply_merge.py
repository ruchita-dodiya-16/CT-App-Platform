"""Tests for AutoFix merge/revert GitHub client and engine auto-merge."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import httpx

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.github.client import GitHubClient
from project_analysis.Auto.github.config import GitHubClientConfig
from project_analysis.Auto.github.models import GitHubCredentials


def _creds() -> GitHubCredentials:
    return GitHubCredentials(token="ghs_test", owner="acme", repo="app", base_branch="main")


def _make_client() -> GitHubClient:
    cfg = GitHubClientConfig(max_retries=1, base_delay_seconds=0, max_delay_seconds=0)
    return GitHubClient(_creds(), config=cfg, sleep_fn=lambda _: None)


class TestMergePR:
    def test_merge_pr_success(self):
        client = _make_client()
        response = httpx.Response(200, json={"sha": "abc123"})
        with patch("httpx.request", return_value=response):
            result = client.merge_pr(42, merge_method="squash")
        assert result["merged"] is True
        assert result["merge_sha"] == "abc123"
        assert result["merge_status"] == "merged"

    def test_merge_pr_conflict_returns_failed(self):
        client = _make_client()
        response = httpx.Response(409, json={"message": "Merge conflict"})
        with patch("httpx.request", return_value=response):
            result = client.merge_pr(7)
        assert result["merged"] is False
        assert result["merge_status"] == "failed"


class TestRevertMerge:
    def test_revert_when_head_matches(self):
        client = _make_client()

        def handler(method, url, **kwargs):
            if method == "GET" and url.endswith("/git/ref/heads/main"):
                resp = httpx.Response(200, json={"object": {"sha": "merge_sha"}})
            elif method == "GET" and "/git/commits/merge_sha" in url:
                resp = httpx.Response(200, json={"parents": [{"sha": "parent_sha"}], "tree": {"sha": "t1"}})
            elif method == "GET" and "/git/commits/parent_sha" in url:
                resp = httpx.Response(200, json={"tree": {"sha": "t0"}})
            elif method == "POST" and "/git/commits" in url:
                resp = httpx.Response(201, json={"sha": "revert_sha"})
            elif method == "PATCH" and "/git/ref/heads/main" in url:
                resp = httpx.Response(200, json={"object": {"sha": "revert_sha"}})
            else:
                resp = httpx.Response(404, json={"message": "not found"})
            return resp

        with patch("httpx.request", side_effect=handler):
            result = client.revert_merge("merge_sha", "main")
        assert result["revert_status"] == "reverted"
        assert result["revert_sha"] == "revert_sha"

    def test_revert_skipped_when_head_differs(self):
        client = _make_client()
        response = httpx.Response(200, json={"object": {"sha": "other_sha"}})
        with patch("httpx.request", return_value=response):
            result = client.revert_merge("merge_sha", "main")
        assert result["revert_status"] == "skipped"


class TestEngineAutoMerge:
    def test_attempt_auto_merge_delegates(self):
        mock_gh = MagicMock(spec=GitHubClient)
        mock_gh.merge_pr.return_value = {"merged": True, "merge_status": "merged", "merge_sha": "abc"}
        engine = AutoFixEngine(project_id=1, github_client=mock_gh, auto_merge=True, enable_ai_reasoner=False)
        meta = engine._attempt_auto_merge(99, finding_id="finding_1")
        mock_gh.merge_pr.assert_called_once()
        assert meta["merge_status"] == "merged"
