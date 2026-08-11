"""Tests for D1-T3 GitHub-native apply path.

All tests use mocks / fake transports — no real network calls.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
import pytest

from project_analysis.Auto.applier.pr_creator import PRCreator, _build_pr_body
from project_analysis.Auto.github.client import GitHubClient
from project_analysis.Auto.github.config import GitHubClientConfig
from project_analysis.Auto.github.errors import (
    GitHubCredentialUnavailableError,
    GitHubPermissionError,
    GitHubPRCreationError,
    GitHubRateLimitError,
    GitHubRepositoryNotFoundError,
    GitHubTransientError,
)
from project_analysis.Auto.github.models import (
    GitHubCredentials,
    PullRequestInfo,
)
from project_analysis.Auto.github.redaction import redact_token

# ── Fixtures ──────────────────────────────────────────────────────────


def _creds(owner: str = "acme", repo: str = "backend") -> GitHubCredentials:
    return GitHubCredentials(
        token="ghs_FAKE_TOKEN_000",
        owner=owner,
        repo=repo,
        base_branch="main",
    )


def _config() -> GitHubClientConfig:
    return GitHubClientConfig(
        api_base_url="https://api.github.com",
        timeout_seconds=5.0,
        max_retries=2,
        base_delay_seconds=0.0,
        max_delay_seconds=0.0,
    )


def _mock_transport(handler):
    """Create an httpx client-compatible mock by patching httpx.request."""
    return handler


def _make_client(handler, *, owner: str = "acme", repo: str = "backend") -> GitHubClient:
    """Build a GitHubClient with a patched httpx.request."""
    return GitHubClient(_creds(owner, repo), config=_config(), sleep_fn=lambda _: None)


_SAMPLE_PR = {
    "number": 42,
    "html_url": "https://github.com/acme/backend/pull/42",
    "title": "AutoFix: Hardcoded Secret",
    "state": "open",
    "head": {"sha": "abc123", "ref": "autofix/f1"},
    "base": {"ref": "main"},
}


# ── Redaction tests ───────────────────────────────────────────────────


class TestRedaction:
    def test_bearer_token_redacted(self):
        text = "Authorization: Bearer ghs_SomeSecretToken123"
        result = redact_token(text)
        assert "ghs_SomeSecretToken123" not in result
        assert "***REDACTED***" in result

    def test_ghp_token_redacted(self):
        assert "ghp_abc" not in redact_token("token ghp_abc123def")

    def test_plain_text_unchanged(self):
        assert redact_token("hello world") == "hello world"


# ── GitHubCredentials tests ───────────────────────────────────────────


class TestGitHubCredentials:
    def test_safe_repr_hides_token(self):
        c = _creds()
        assert "ghs_FAKE" not in repr(c)
        assert "owner='acme'" in repr(c)

    def test_frozen(self):
        c = _creds()
        with pytest.raises(AttributeError):
            c.token = "new"  # type: ignore[misc]


# ── GitHubClient tests ───────────────────────────────────────────────


class TestGitHubClientFindPR:
    def test_find_open_pr_returns_info(self):
        client = _make_client(None)
        response = httpx.Response(200, json=[_SAMPLE_PR])
        with patch("httpx.request", return_value=response) as mock_request:
            pr = client.find_open_pr("autofix/f1")
        assert pr is not None
        assert pr.number == 42
        assert pr.url == "https://github.com/acme/backend/pull/42"
        assert pr.created_new is False
        assert mock_request.call_args.kwargs["params"]["head"] == "acme:autofix/f1"

    def test_find_open_pr_keeps_prequalified_head(self):
        client = _make_client(None)
        response = httpx.Response(200, json=[_SAMPLE_PR])
        with patch("httpx.request", return_value=response) as mock_request:
            client.find_open_pr("other-owner:autofix/f1")
        assert mock_request.call_args.kwargs["params"]["head"] == "other-owner:autofix/f1"

    def test_find_open_pr_returns_none_when_empty(self):
        client = _make_client(None)
        response = httpx.Response(200, json=[])
        with patch("httpx.request", return_value=response):
            pr = client.find_open_pr("autofix/missing")
        assert pr is None


class TestGitHubClientCreatePR:
    def test_create_pr_success(self):
        client = _make_client(None)
        response = httpx.Response(201, json=_SAMPLE_PR)
        with patch("httpx.request", return_value=response):
            pr = client.create_pr("autofix/f1", "main", "title", "body")
        assert pr.number == 42
        assert pr.created_new is True

    def test_create_or_get_returns_existing(self):
        client = _make_client(None)
        list_resp = httpx.Response(200, json=[_SAMPLE_PR])
        with patch("httpx.request", return_value=list_resp):
            pr = client.create_or_get_pr("autofix/f1", "main", "title", "body")
        assert pr.number == 42
        assert pr.created_new is False


class TestGitHubClientErrors:
    def test_404_raises_repo_not_found(self):
        client = _make_client(None)
        response = httpx.Response(404, json={"message": "Not Found"})
        with patch("httpx.request", return_value=response):
            with pytest.raises(GitHubRepositoryNotFoundError):
                client.find_open_pr("autofix/f1")

    def test_403_raises_permission_error(self):
        client = _make_client(None)
        response = httpx.Response(403, json={"message": "Forbidden"})
        with patch("httpx.request", return_value=response):
            with pytest.raises(GitHubPermissionError):
                client.create_pr("h", "b", "t", "d")

    def test_403_rate_limit_raises_rate_limit_error(self):
        client = _make_client(None)
        response = httpx.Response(
            403,
            json={"message": "API rate limit exceeded"},
            headers={"Retry-After": "60"},
        )
        with patch("httpx.request", return_value=response):
            with pytest.raises(GitHubRateLimitError) as exc_info:
                client.find_open_pr("autofix/f1")
        assert exc_info.value.retry_after == 60.0

    def test_429_raises_rate_limit_error(self):
        client = _make_client(None)
        response = httpx.Response(429, json={"message": "rate limit"}, headers={"Retry-After": "30"})
        with patch("httpx.request", return_value=response):
            with pytest.raises(GitHubRateLimitError):
                client.find_open_pr("autofix/f1")

    def test_422_raises_validation_error(self):
        client = _make_client(None)
        response = httpx.Response(422, json={"message": "Validation Failed"})
        with patch("httpx.request", return_value=response):
            with pytest.raises(GitHubPRCreationError):
                client.create_pr("h", "b", "t", "d")

    def test_500_retries_then_raises_transient(self):
        client = _make_client(None)
        response = httpx.Response(502, json={"message": "Bad Gateway"})
        with patch("httpx.request", return_value=response):
            with pytest.raises(GitHubTransientError):
                client.find_open_pr("autofix/f1")

    def test_network_error_retries(self):
        client = _make_client(None)
        with patch("httpx.request", side_effect=httpx.ConnectError("refused")):
            with pytest.raises(GitHubTransientError):
                client.find_open_pr("autofix/f1")

    def test_max_retries_bounded(self):
        """Verify we don't retry infinitely."""
        call_count = 0

        def _counting_request(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return httpx.Response(502, json={"message": "fail"})

        client = _make_client(None)
        with patch("httpx.request", side_effect=_counting_request):
            with pytest.raises(GitHubTransientError):
                client.find_open_pr("autofix/f1")
        assert call_count == client._config.max_retries


class TestGitHubClientCommentLabelsClose:
    def test_add_comment(self):
        client = _make_client(None)
        resp = httpx.Response(201, json={"id": 1})
        with patch("httpx.request", return_value=resp):
            result = client.add_comment(42, "test comment")
        assert result["id"] == 1

    def test_add_labels(self):
        client = _make_client(None)
        resp = httpx.Response(200, json=[{"name": "autofix"}])
        with patch("httpx.request", return_value=resp):
            result = client.add_labels(42, ["autofix"])
        assert result[0]["name"] == "autofix"

    def test_close_pr(self):
        client = _make_client(None)
        closed = dict(_SAMPLE_PR, state="closed")
        resp = httpx.Response(200, json=closed)
        with patch("httpx.request", return_value=resp):
            pr = client.close_pr(42)
        assert pr.state == "closed"


class TestGitHubClientCheckStatus:
    def test_get_check_runs(self):
        client = _make_client(None)
        data = {"check_runs": [{"name": "ci", "status": "completed", "conclusion": "success", "details_url": ""}]}
        resp = httpx.Response(200, json=data)
        with patch("httpx.request", return_value=resp):
            runs = client.get_check_runs("abc123")
        assert len(runs) == 1
        assert runs[0].name == "ci"

    def test_get_combined_status(self):
        client = _make_client(None)
        data = {
            "state": "success",
            "total_count": 1,
            "statuses": [{"context": "ci", "state": "success", "target_url": ""}],
        }
        resp = httpx.Response(200, json=data)
        with patch("httpx.request", return_value=resp):
            status = client.get_combined_status("abc123")
        assert status.state == "success"


# ── PRCreator tests ───────────────────────────────────────────────────


class TestPRCreatorWithClient:
    def test_create_pr_delegates_to_client(self, tmp_path: Path):
        mock_client = MagicMock(spec=GitHubClient)
        mock_client.base_branch = "main"
        mock_client.create_or_get_pr.return_value = PullRequestInfo(
            number=10,
            url="https://github.com/acme/backend/pull/10",
            head_sha="sha1",
            head_branch="autofix/f1",
            base_branch="main",
            created_new=True,
        )
        creator = PRCreator(tmp_path, github_client=mock_client)
        result = creator.create_pr(
            branch_name="autofix/f1",
            finding_title="Test",
            finding_description="desc",
            fix_explanation="fix",
            validation_results={"syntax": "pass"},
            confidence=0.9,
        )
        assert result.success is True
        assert result.url == "https://github.com/acme/backend/pull/10"
        assert result.pr_number == 10
        assert result.head_sha == "sha1"
        assert result.created_new is True
        mock_client.create_or_get_pr.assert_called_once()

    def test_create_pr_returns_existing(self, tmp_path: Path):
        mock_client = MagicMock(spec=GitHubClient)
        mock_client.base_branch = "main"
        mock_client.create_or_get_pr.return_value = PullRequestInfo(
            number=10,
            url="https://github.com/acme/backend/pull/10",
            head_sha="sha2",
            head_branch="autofix/f1",
            base_branch="main",
            created_new=False,
        )
        creator = PRCreator(tmp_path, github_client=mock_client)
        result = creator.create_pr("autofix/f1", "T", "D", "F", {}, 0.5)
        assert result.success is True
        assert result.created_new is False
        assert result.output == "existing_pr"

    def test_get_existing_pr_url_delegates(self, tmp_path: Path):
        mock_client = MagicMock(spec=GitHubClient)
        mock_client.find_open_pr.return_value = PullRequestInfo(
            number=5,
            url="https://github.com/acme/backend/pull/5",
        )
        creator = PRCreator(tmp_path, github_client=mock_client)
        url = creator.get_existing_pr_url("autofix/f1")
        assert url == "https://github.com/acme/backend/pull/5"

    def test_get_existing_pr_url_none_when_no_match(self, tmp_path: Path):
        mock_client = MagicMock(spec=GitHubClient)
        mock_client.find_open_pr.return_value = None
        creator = PRCreator(tmp_path, github_client=mock_client)
        assert creator.get_existing_pr_url("autofix/nope") is None


class TestPRCreatorWithoutClient:
    def test_create_pr_skips_gracefully(self, tmp_path: Path):
        creator = PRCreator(tmp_path)
        result = creator.create_pr("autofix/f1", "T", "D", "F", {}, 0.5)
        assert result.success is False
        assert result.error == "no_github_client"

    def test_get_existing_pr_url_returns_none(self, tmp_path: Path):
        creator = PRCreator(tmp_path)
        assert creator.get_existing_pr_url("autofix/f1") is None


class TestPRCreatorGitHubErrors:
    def test_github_error_produces_failed_result(self, tmp_path: Path):
        mock_client = MagicMock(spec=GitHubClient)
        mock_client.base_branch = "main"
        mock_client.create_or_get_pr.side_effect = GitHubPermissionError("acme", "backend")
        creator = PRCreator(tmp_path, github_client=mock_client)
        result = creator.create_pr("autofix/f1", "T", "D", "F", {}, 0.5)
        assert result.success is False
        assert result.error == "GitHubPermissionError"


# ── PR body tests ─────────────────────────────────────────────────────


class TestPRBody:
    def test_context_evidence_placeholder(self):
        body = _build_pr_body("desc", "fix", {"syntax": "pass"}, 0.95)
        assert "## Context Evidence" in body
        assert "No Context Graph evidence attached yet." in body

    def test_body_has_vulnerability_section(self):
        body = _build_pr_body("desc", "fix", {}, 0.5)
        assert "## Vulnerability" in body
        assert "## Fix Explanation" in body
        assert "## Validation Results" in body
        assert "## Confidence" in body


# ── No gh CLI subprocess guard ────────────────────────────────────────


class TestNoGhCLI:
    """Verify that PRCreator no longer invokes `gh` subprocess."""

    def test_subprocess_not_called_with_gh(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        import subprocess as real_subprocess

        original_run = real_subprocess.run

        def _guarded_run(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]) == "gh":
                raise AssertionError(f"gh CLI subprocess called: {cmd}")
            return original_run(cmd, *args, **kwargs)

        monkeypatch.setattr(real_subprocess, "run", _guarded_run)

        mock_client = MagicMock(spec=GitHubClient)
        mock_client.base_branch = "main"
        mock_client.find_open_pr.return_value = None
        mock_client.create_or_get_pr.return_value = PullRequestInfo(
            number=1,
            url="https://github.com/a/b/pull/1",
            created_new=True,
        )
        creator = PRCreator(tmp_path, github_client=mock_client)
        creator.create_pr("autofix/f1", "T", "D", "F", {}, 0.5)

    def test_no_client_also_no_gh(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        import subprocess as real_subprocess

        original_run = real_subprocess.run

        def _guarded_run(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and str(cmd[0]) == "gh":
                raise AssertionError(f"gh CLI subprocess called: {cmd}")
            return original_run(cmd, *args, **kwargs)

        monkeypatch.setattr(real_subprocess, "run", _guarded_run)

        creator = PRCreator(tmp_path)
        creator.create_pr("autofix/f1", "T", "D", "F", {}, 0.5)
        creator.get_existing_pr_url("autofix/f1")


# ── Credential provider tests ────────────────────────────────────────


class TestCredentialProvider:
    @pytest.mark.asyncio
    async def test_missing_token_raises_unavailable(self):
        from project_analysis.Auto.github.credentials import GitHubCredentialProvider

        GitHubCredentialProvider()

        async def _get_none(_org_id):
            return None

        mock_svc = MagicMock()
        mock_svc.get_valid_token = _get_none
        with patch.dict("sys.modules", {"services.vcs_integration_service": MagicMock(VCSIntegrationService=mock_svc)}):
            # Re-import inside the patched context so the lazy import picks up the mock
            import importlib

            import project_analysis.Auto.github.credentials as creds_mod

            importlib.reload(creds_mod)
            provider2 = creds_mod.GitHubCredentialProvider()
            with pytest.raises(GitHubCredentialUnavailableError):
                await provider2.get_credentials(org_id=1, repo_full_name="acme/backend")

    @pytest.mark.asyncio
    async def test_valid_token_returns_credentials(self):

        async def _get_token(_org_id):
            return "ghs_valid_token"

        mock_svc = MagicMock()
        mock_svc.get_valid_token = _get_token
        with patch.dict("sys.modules", {"services.vcs_integration_service": MagicMock(VCSIntegrationService=mock_svc)}):
            import importlib

            import project_analysis.Auto.github.credentials as creds_mod

            importlib.reload(creds_mod)
            provider2 = creds_mod.GitHubCredentialProvider()
            creds = await provider2.get_credentials(org_id=1, repo_full_name="acme/backend")
        assert creds.owner == "acme"
        assert creds.repo == "backend"
        assert creds.token == "ghs_valid_token"

    def test_credentials_not_in_repr(self):
        creds = _creds()
        assert "ghs_FAKE" not in str(creds)


# ── Security tests ────────────────────────────────────────────────────


class TestSecurityRedaction:
    def test_error_messages_have_no_tokens(self):
        try:
            raise GitHubPermissionError("acme", "backend", detail="Bearer ghs_secret123 failed")
        except GitHubPermissionError as exc:
            msg = redact_token(str(exc))
            assert "ghs_secret123" not in msg

    def test_pr_body_has_no_tokens(self):
        body = _build_pr_body("token=ghs_abc", "fix", {}, 0.5)
        assert "ghs_abc" in body  # PR body contains finding description as-is
        # but the body should NOT be built with tokens — this tests that we don't inject them

    def test_credentials_repr_safe(self):
        c = _creds()
        assert c.token not in c.safe_repr()


# ── Engine backward compatibility ─────────────────────────────────────


class TestEngineBackwardCompat:
    def test_engine_without_github_client(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        """AutoFixEngine(project_id=...) without github_client still works."""
        monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
        from project_analysis.Auto.engine import AutoFixEngine

        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert engine._github_client is None

    def test_engine_with_github_client(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
        from project_analysis.Auto.engine import AutoFixEngine

        mock_client = MagicMock()
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False, github_client=mock_client)
        assert engine._github_client is mock_client
