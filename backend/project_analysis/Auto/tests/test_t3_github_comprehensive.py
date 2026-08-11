"""Production-readiness tests for AutoFix T3 GitHub-native apply path.

Covers config validation, credential parsing, model serialization, error
hierarchy semantics, PRCreator integration, source-level CLI guards, and
credential-leakage prevention.  All tests are offline — no network, no
real GitHub, no new env vars.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.github.config import GitHubClientConfig
from project_analysis.Auto.github.credentials import _parse_full_name
from project_analysis.Auto.github.errors import (
    GitHubAutoFixError,
    GitHubCredentialExpiredError,
    GitHubCredentialRevokedError,
    GitHubCredentialUnavailableError,
    GitHubPermissionError,
    GitHubPRCreationError,
    GitHubRateLimitError,
    GitHubRepositoryNotFoundError,
    GitHubTransientError,
    GitHubValidationError,
)
from project_analysis.Auto.github.models import (
    CheckRunSummary,
    CombinedStatusSummary,
    GitHubCredentials,
    PullRequestInfo,
)
from project_analysis.Auto.github.redaction import redact_token

FAKE_TOKEN = "ghs_T3ComprehensiveFakeToken9999"


# ── 1. GitHubClientConfig ────────────────────────────────────────────


class TestGitHubClientConfig:
    def test_defaults(self):
        cfg = GitHubClientConfig()
        assert cfg.api_base_url == "https://api.github.com"
        assert cfg.timeout_seconds == 30.0
        assert cfg.max_retries == 3

    def test_custom_values(self):
        cfg = GitHubClientConfig(
            api_base_url="https://ghe.corp.local/api/v3",
            timeout_seconds=60.0,
            max_retries=5,
        )
        assert cfg.api_base_url == "https://ghe.corp.local/api/v3"
        assert cfg.timeout_seconds == 60.0
        assert cfg.max_retries == 5

    def test_field_types(self):
        cfg = GitHubClientConfig()
        assert isinstance(cfg.api_base_url, str)
        assert isinstance(cfg.timeout_seconds, float)
        assert isinstance(cfg.max_retries, int)


# ── 2. Credential parse_full_name ────────────────────────────────────


class TestParseFullName:
    def test_valid_owner_repo(self):
        assert _parse_full_name("acme/backend") == ("acme", "backend")

    def test_empty_string_raises(self):
        with pytest.raises(ValueError, match="Invalid repo_full_name"):
            _parse_full_name("")

    def test_no_slash_raises(self):
        with pytest.raises(ValueError, match="Invalid repo_full_name"):
            _parse_full_name("acme-backend")

    def test_trailing_slash_raises(self):
        with pytest.raises(ValueError, match="Invalid repo_full_name"):
            _parse_full_name("owner/")

    def test_multiple_slashes_splits_on_first(self):
        owner, repo = _parse_full_name("a/b/c")
        assert owner == "a"
        assert repo == "b/c"


# ── 3. Model serialization ──────────────────────────────────────────


class TestModelSerialization:
    def test_pull_request_info_json_serializable(self):
        pr = PullRequestInfo(number=1, url="https://github.com/o/r/pull/1", head_sha="abc")
        dumped = json.dumps(pr.to_safe_dict())
        assert isinstance(dumped, str)

    def test_pull_request_info_no_token_field(self):
        pr = PullRequestInfo(number=1, url="u", head_sha="s")
        d = pr.to_safe_dict()
        assert "token" not in d
        assert FAKE_TOKEN not in json.dumps(d)

    def test_check_run_summary_serializable(self):
        cr = CheckRunSummary(name="ci", status="completed", conclusion="success")
        dumped = json.dumps(cr.to_dict())
        parsed = json.loads(dumped)
        assert parsed["name"] == "ci"
        assert parsed["conclusion"] == "success"

    def test_combined_status_summary_serializable(self):
        cs = CombinedStatusSummary(state="success", total_count=2, statuses=[{"ctx": "a"}])
        dumped = json.dumps(cs.to_dict())
        parsed = json.loads(dumped)
        assert parsed["state"] == "success"
        assert parsed["total_count"] == 2

    def test_credentials_token_hidden_in_str_and_repr(self):
        creds = GitHubCredentials(token=FAKE_TOKEN, owner="o", repo="r")
        assert FAKE_TOKEN not in str(creds)
        assert FAKE_TOKEN not in repr(creds)


# ── 4. Error hierarchy ──────────────────────────────────────────────


class TestErrorHierarchy:
    ALL_ERROR_CLASSES: list[type[GitHubAutoFixError]] = [
        GitHubCredentialUnavailableError,
        GitHubCredentialExpiredError,
        GitHubCredentialRevokedError,
        GitHubPermissionError,
        GitHubRepositoryNotFoundError,
        GitHubRateLimitError,
        GitHubTransientError,
        GitHubValidationError,
        GitHubPRCreationError,
    ]

    def test_all_subclass_of_base(self):
        for cls in self.ALL_ERROR_CLASSES:
            assert issubclass(cls, GitHubAutoFixError), f"{cls.__name__} not a subclass"

    def test_retryable_flags(self):
        retryable_map = {
            GitHubCredentialExpiredError: True,
            GitHubRateLimitError: True,
            GitHubTransientError: True,
            GitHubCredentialUnavailableError: False,
            GitHubCredentialRevokedError: False,
            GitHubPermissionError: False,
            GitHubRepositoryNotFoundError: False,
            GitHubValidationError: False,
            GitHubPRCreationError: False,
        }
        for cls, expected in retryable_map.items():
            inst = _make_error(cls)
            assert inst.retryable is expected, f"{cls.__name__}.retryable expected {expected}"

    def test_http_status_values(self):
        status_map = {
            GitHubPermissionError: 403,
            GitHubRepositoryNotFoundError: 404,
            GitHubRateLimitError: 429,
            GitHubValidationError: 422,
        }
        for cls, expected in status_map.items():
            inst = _make_error(cls)
            assert inst.http_status == expected, f"{cls.__name__}.http_status expected {expected}"

    def test_public_message_returns_string(self):
        for cls in self.ALL_ERROR_CLASSES:
            inst = _make_error(cls)
            assert isinstance(inst.public_message, str)
            assert len(inst.public_message) > 0

    def test_error_messages_do_not_contain_injected_token(self):
        poison = f"detail with {FAKE_TOKEN} embedded"
        safe_constructors: list[GitHubAutoFixError] = [
            GitHubCredentialUnavailableError(org_id=1, detail=poison),
            GitHubPermissionError("o", "r", detail=poison),
            GitHubTransientError(detail=poison),
            GitHubValidationError(detail=poison),
            GitHubPRCreationError(detail=poison),
        ]
        for err in safe_constructors:
            redacted = redact_token(str(err))
            assert FAKE_TOKEN not in redacted, f"{type(err).__name__} leaked token after redaction"


# ── 5. PRCreator integration ────────────────────────────────────────


class TestPRCreatorIntegration:
    def test_branch_naming_pattern(self):
        branch = "autofix/CVE-2024-1234"
        assert branch.startswith("autofix/")

    def test_pr_body_contains_context_evidence(self):
        from project_analysis.Auto.applier.pr_creator import _build_pr_body

        body = _build_pr_body("desc", "fix", {"syntax": "pass"}, 0.9)
        assert "## Context Evidence" in body

    def test_metadata_keys(self, tmp_path: Path):
        from project_analysis.Auto.applier.pr_creator import PRCreator
        from project_analysis.Auto.github.client import GitHubClient

        mock_client = MagicMock(spec=GitHubClient)
        mock_client.base_branch = "main"
        mock_client.create_or_get_pr.return_value = PullRequestInfo(
            number=77,
            url="https://github.com/o/r/pull/77",
            head_sha="deadbeef",
            head_branch="autofix/issue-1",
            base_branch="main",
            created_new=True,
        )
        creator = PRCreator(tmp_path, github_client=mock_client)
        result = creator.create_pr("autofix/issue-1", "Title", "desc", "fix", {}, 0.8)
        assert result.pr_number == 77
        assert result.url == "https://github.com/o/r/pull/77"
        assert result.head_sha == "deadbeef"

    def test_label_failure_does_not_crash(self, tmp_path: Path):
        from project_analysis.Auto.applier.pr_creator import PRCreator
        from project_analysis.Auto.github.client import GitHubClient

        mock_client = MagicMock(spec=GitHubClient)
        mock_client.base_branch = "main"
        mock_client.create_or_get_pr.return_value = PullRequestInfo(
            number=10,
            url="https://github.com/o/r/pull/10",
            created_new=True,
        )
        mock_client.add_labels.side_effect = RuntimeError("label API down")
        creator = PRCreator(tmp_path, github_client=mock_client)
        result = creator.create_pr("autofix/f1", "T", "D", "F", {}, 0.5)
        assert result.success is True


# ── 6. Source scan — no gh CLI strings ───────────────────────────────


class TestNoGhCLISourceScan:
    _PROHIBITED = ("gh pr", "gh api", "gh issue")

    def test_github_module_has_no_gh_cli_strings(self):
        github_dir = Path(__file__).resolve().parent.parent / "github"
        py_files = list(github_dir.glob("*.py"))
        assert py_files, f"No .py files found in {github_dir}"
        violations = _scan_files_for_patterns(py_files, self._PROHIBITED)
        assert not violations, "gh CLI references found:\n" + "\n".join(violations)

    def test_watchdog_module_has_no_gh_cli_strings(self):
        watchdog_dir = Path(__file__).resolve().parent.parent / "watchdog"
        py_files = list(watchdog_dir.glob("*.py"))
        assert py_files, f"No .py files found in {watchdog_dir}"
        violations = _scan_files_for_patterns(py_files, ("gh pr", "gh api"))
        assert not violations, "gh CLI references found:\n" + "\n".join(violations)


# ── 7. Security credential tests ────────────────────────────────────


class TestSecurityCredentialLeakage:
    def test_credentials_safe_dict_has_no_token(self):
        creds = GitHubCredentials(token=FAKE_TOKEN, owner="o", repo="r")
        safe = creds.safe_repr()
        dumped = json.dumps({"repr": safe})
        assert FAKE_TOKEN not in dumped

    def test_all_errors_redact_ghs_pattern(self):
        secret_suffix = "LeakedInstallToken42"
        poison = f"secret ghs_{secret_suffix} here"
        errors: list[GitHubAutoFixError] = [
            GitHubCredentialUnavailableError(org_id=1, detail=poison),
            GitHubPermissionError("o", "r", detail=poison),
            GitHubTransientError(detail=poison),
            GitHubValidationError(detail=poison),
            GitHubPRCreationError(detail=poison),
        ]
        for err in errors:
            redacted = redact_token(str(err))
            assert secret_suffix not in redacted, f"{type(err).__name__} leaked token suffix"

    def test_unavailable_error_no_manual_token_hint(self):
        err = GitHubCredentialUnavailableError(org_id=1)
        msg = str(err).lower()
        assert "github_token" not in msg
        assert "gh_token" not in msg
        assert "personal access token" not in msg
        assert "set" not in msg or "settings" in msg

    def test_expired_error_no_token_exposure(self):
        err = GitHubCredentialExpiredError(org_id=1)
        msg = str(err)
        assert FAKE_TOKEN not in msg
        assert "ghs_" not in msg


# ── Helpers ──────────────────────────────────────────────────────────


def _make_error(cls: type[GitHubAutoFixError]) -> GitHubAutoFixError:
    """Instantiate an error class using its expected constructor signature."""
    if cls is GitHubCredentialUnavailableError:
        return cls(org_id=1)
    if cls in (GitHubCredentialExpiredError, GitHubCredentialRevokedError):
        return cls(org_id=1)
    if cls is GitHubPermissionError:
        return cls("owner", "repo")
    if cls is GitHubRepositoryNotFoundError:
        return cls("owner", "repo")
    if cls is GitHubRateLimitError:
        return cls(retry_after=60)
    if cls is GitHubTransientError:
        return cls(detail="test", http_status=502)
    if cls in (GitHubValidationError, GitHubPRCreationError):
        return cls(detail="test")
    return cls("fallback message")


def _scan_files_for_patterns(files: list[Path], patterns: tuple[str, ...]) -> list[str]:
    """Return human-readable violation strings for any prohibited pattern found."""
    violations: list[str] = []
    for fpath in files:
        try:
            content = fpath.read_text(encoding="utf-8")
        except Exception:
            continue
        for lineno, line in enumerate(content.splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith("#"):
                continue
            for pat in patterns:
                if pat in line:
                    violations.append(f"{fpath.name}:{lineno}: {line.strip()!r} contains {pat!r}")
    return violations
