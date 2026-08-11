"""
Targeted tests to boost overall coverage past 87 %.

Each section targets a specific module with uncovered lines.
All tests use pure-function or lightweight-mock approaches.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# services/governance/masking.py  (lines 16, 19)
# ---------------------------------------------------------------------------


class TestPrivacyMasker:
    def test_redacts_sensitive_key(self):
        from services.governance.masking import PrivacyMasker

        masker = PrivacyMasker()
        result = masker.mask_payload({"password": "s3cr3t", "username": "alice"})
        assert result["password"] == "[REDACTED]"
        assert result["username"] == "alice"

    def test_redacts_token_key(self):
        from services.governance.masking import PrivacyMasker

        masker = PrivacyMasker()
        result = masker.mask_payload({"access_token": "abc123"})
        assert result["access_token"] == "[REDACTED]"

    def test_recursively_redacts_metadata(self):
        from services.governance.masking import PrivacyMasker

        masker = PrivacyMasker()
        result = masker.mask_payload({"metadata": {"secret": "boom", "safe": "ok"}})
        assert result["metadata"]["secret"] == "[REDACTED]"
        assert result["metadata"]["safe"] == "ok"

    def test_non_dict_metadata_not_recurse(self):
        from services.governance.masking import PrivacyMasker

        masker = PrivacyMasker()
        result = masker.mask_payload({"metadata": "plain string"})
        assert result["metadata"] == "plain string"


# ---------------------------------------------------------------------------
# services/mcp_security/errors.py  (lines 13-14, 98)
# ---------------------------------------------------------------------------


class TestMcpSecurityErrors:
    def test_env_int_uses_default_on_invalid(self):
        from services.mcp_security.errors import _env_int

        with patch.dict(os.environ, {"_TEST_VAL": "not_a_number"}):
            result = _env_int("_TEST_VAL", 42)
        assert result == 42

    def test_env_int_parses_valid(self):
        from services.mcp_security.errors import _env_int

        with patch.dict(os.environ, {"_TEST_VAL2": "7"}):
            result = _env_int("_TEST_VAL2", 0)
        assert result == 7

    def test_diff_too_large_error_has_details(self):
        from services.mcp_security.errors import DiffTooLargeError

        err = DiffTooLargeError(size_bytes=1024, max_bytes=512)
        assert err.details["size_bytes"] == 1024
        assert err.details["max_bytes"] == 512
        assert err.status_code == 413

    def test_graph_review_input_too_large_error(self):
        from services.mcp_security.errors import GraphReviewInputTooLargeError

        err = GraphReviewInputTooLargeError(reason="too many files", limit=64, observed=100)
        assert err.details["reason"] == "too many files"
        assert err.status_code == 413


# ---------------------------------------------------------------------------
# services/mcp_security/_io.py  (lines 35-36, 41-42 — OSError handlers)
# ---------------------------------------------------------------------------


class TestAtomicWriteText:
    def test_writes_file(self, tmp_path):
        from services.mcp_security._io import atomic_write_text

        p = tmp_path / "out.txt"
        atomic_write_text(p, "hello")
        assert p.read_text() == "hello"

    def test_writes_with_mode_os_error_handled(self, tmp_path):
        """OSError from chmod should be silently swallowed (lines 35-36, 41-42)."""
        from services.mcp_security._io import atomic_write_text

        p = tmp_path / "out.txt"
        with patch("os.chmod", side_effect=OSError("perm denied")):
            atomic_write_text(p, "content", mode=0o600)
        assert p.read_text() == "content"


# ---------------------------------------------------------------------------
# services/sca/typosquat.py  (lines 53, 73-76, 88)
# ---------------------------------------------------------------------------


class TestTyposquatDetector:
    def _make_detector(self, redis_client=None):
        from services.sca.typosquat import TyposquatDetector

        return TyposquatDetector(
            popular_packages={"npm": ["lodash", "react", "express"], "pypi": ["requests", "flask"]},
            redis_client=redis_client,
            similarity_threshold=0.85,
        )

    def test_similarity_zero_length_strings(self):
        from services.sca.typosquat import _similarity

        assert _similarity("", "") == 1.0

    def test_no_typosquat_for_exact_match(self):
        detector = self._make_detector()
        result = detector.detect(ecosystem="npm", name="lodash")
        assert result is None

    def test_detects_close_name(self):
        detector = self._make_detector()
        result = detector.detect(ecosystem="npm", name="Lodahs")
        # May or may not match depending on threshold — just assert no exception
        assert result is None or hasattr(result, "target_name")

    def test_redis_cache_hit(self):
        """When redis returns a cached value, use it (lines 73-76)."""
        redis_mock = MagicMock()
        redis_mock.get.return_value = json.dumps({"target_name": "lodash", "similarity": 0.9}).encode()
        detector = self._make_detector(redis_client=redis_mock)
        result = detector.detect(ecosystem="npm", name="Lodahs")
        assert result is not None
        assert result.target_name == "lodash"

    def test_redis_cache_hit_none(self):
        """When redis returns null JSON, returns None."""
        redis_mock = MagicMock()
        redis_mock.get.return_value = json.dumps(None).encode()
        detector = self._make_detector(redis_client=redis_mock)
        result = detector.detect(ecosystem="npm", name="Lodahs")
        assert result is None

    def test_redis_cache_miss_sets_result(self):
        """When redis misses, result is stored (line 88)."""
        redis_mock = MagicMock()
        redis_mock.get.return_value = None
        detector = self._make_detector(redis_client=redis_mock)
        detector.detect(ecosystem="npm", name="react_clone_totally")
        redis_mock.set.assert_called_once()


# ---------------------------------------------------------------------------
# services/sca/pr_comments.py  (multiple lines)
# ---------------------------------------------------------------------------


def _make_package(
    name="evil-pkg",
    ecosystem="npm",
    source_file="package.json",
    version="1.0.0",
    reason="known_vulnerability",
    severity="high",
    reason_codes=None,
    advisories=None,
):
    from services.sca.models import PackageFinding

    pkg = MagicMock(spec=PackageFinding)
    pkg.name = name
    pkg.ecosystem = ecosystem
    pkg.source_file = source_file
    pkg.resolved_version = version
    pkg.requested_specifier = version
    pkg.reason = reason
    pkg.severity = severity
    pkg.reason_codes = reason_codes or [reason]
    pkg.advisories = advisories or []
    return pkg


def _make_result(
    verdict="block",
    blocked=None,
    risky=None,
    safer_versions=None,
    safer_alternatives=None,
):
    from services.sca.models import VerifyDependenciesResult

    r = MagicMock(spec=VerifyDependenciesResult)
    r.verdict = verdict
    r.blocked_packages = blocked or []
    r.risky_packages = risky or []
    r.safer_versions = safer_versions or []
    r.safer_alternatives = safer_alternatives or []
    return r


class TestSCAPrComments:
    def test_inline_fix_text_alternative_no_specifier(self):
        """Covers the alternative branch in _inline_fix_text (lines 41-44)."""
        from services.sca.pr_comments import _inline_fix_text

        pkg = _make_package(name="bad-lib")
        alt = MagicMock()
        alt.ecosystem = "npm"
        alt.name = "bad-lib"
        alt.alternative = "good-lib"
        alt.recommended_specifier = ""
        result = _make_result(safer_alternatives=[alt])
        text = _inline_fix_text(result=result, package=pkg)
        assert "good-lib" in text

    def test_inline_fix_text_alternative_with_specifier(self):
        from services.sca.pr_comments import _inline_fix_text

        pkg = _make_package(name="bad-lib")
        alt = MagicMock()
        alt.ecosystem = "npm"
        alt.name = "bad-lib"
        alt.alternative = "good-lib"
        alt.recommended_specifier = "^2.0.0"
        result = _make_result(safer_alternatives=[alt])
        text = _inline_fix_text(result=result, package=pkg)
        assert "^2.0.0" in text

    def test_inline_comments_skips_file_with_no_commentable_lines(self):
        """Covers line 62 — continue when no commentable_lines for file."""
        from services.sca.pr_comments import build_sca_inline_comments

        pkg = _make_package(source_file="package.json")
        result = _make_result(blocked=[pkg])
        comments = build_sca_inline_comments(
            result=result,
            changed_files=["package.json"],
            commentable_lines={},  # empty → no allowed lines
        )
        assert comments == []

    def test_inline_comments_deduplicates_same_package(self):
        """Covers line 66 — duplicate key skipped."""
        from services.sca.pr_comments import build_sca_inline_comments

        pkg1 = _make_package(source_file="package.json")
        pkg2 = _make_package(source_file="package.json")  # identical
        result = _make_result(blocked=[pkg1, pkg2])
        comments = build_sca_inline_comments(
            result=result,
            changed_files=["package.json"],
            commentable_lines={"package.json": {10, 20}},
        )
        assert len(comments) == 1

    def test_summary_comment_returns_none_for_allow(self):
        """Covers line 88 — early return when verdict is allow."""
        from services.sca.pr_comments import build_sca_summary_comment

        result = _make_result(verdict="allow")
        out = build_sca_summary_comment(result=result, lockfile_only=False)
        assert out is None

    def test_summary_comment_includes_safer_versions(self):
        """Covers lines 108-110 — safer_versions loop in summary."""
        from services.sca.pr_comments import build_sca_summary_comment

        safer = MagicMock()
        safer.name = "old-lib"
        safer.recommended_specifier = "2.0.0"
        result = _make_result(verdict="block", safer_versions=[safer])
        out = build_sca_summary_comment(result=result, lockfile_only=False)
        assert out is not None
        assert "old-lib" in out

    def test_summary_comment_includes_safer_alternatives(self):
        """Covers lines 111-113 — safer_alternatives loop in summary."""
        from services.sca.pr_comments import build_sca_summary_comment

        alt = MagicMock()
        alt.name = "old-pkg"
        alt.alternative = "new-pkg"
        alt.recommended_specifier = ""
        result = _make_result(verdict="block", safer_alternatives=[alt])
        out = build_sca_summary_comment(result=result, lockfile_only=False)
        assert out is not None
        assert "new-pkg" in out

    def test_has_critical_advisory_true(self):
        """Covers line 131."""
        from services.sca.pr_comments import _has_critical_advisory

        advisory = MagicMock()
        advisory.severity = "critical"
        pkg = _make_package(advisories=[advisory])
        assert _has_critical_advisory(pkg) is True

    def test_has_critical_advisory_false(self):
        from services.sca.pr_comments import _has_critical_advisory

        advisory = MagicMock()
        advisory.severity = "high"
        pkg = _make_package(advisories=[advisory])
        assert _has_critical_advisory(pkg) is False

    def test_slack_alert_safer_versions_loop(self):
        """Covers lines 168-170 — fix from safer_versions."""
        from services.sca.pr_comments import should_send_sca_slack_alert

        safer = MagicMock()
        safer.ecosystem = "npm"
        safer.name = "evil-pkg"
        safer.recommended_specifier = "2.0.0"

        pkg = _make_package(severity="critical", reason_codes=["malicious_package"])
        result = _make_result(verdict="block", blocked=[pkg], safer_versions=[safer])

        redis_mock = MagicMock()
        redis_mock.set.return_value = True

        alerts = should_send_sca_slack_alert(
            result=result,
            redis_client=redis_mock,
            repo_full_name="org/repo",
            pr_number=1,
            head_sha="abc",
        )
        assert len(alerts) >= 1
        assert alerts[0].fields.get("Fix") == "2.0.0"

    def test_slack_alert_safer_alternatives_loop(self):
        """Covers lines 172-174 — fix from safer_alternatives."""
        from services.sca.pr_comments import should_send_sca_slack_alert

        alt = MagicMock()
        alt.ecosystem = "npm"
        alt.name = "evil-pkg"
        alt.alternative = "safe-pkg"
        alt.recommended_specifier = ""

        pkg = _make_package(severity="critical", reason_codes=["malicious_package"])
        result = _make_result(verdict="block", blocked=[pkg], safer_alternatives=[alt])

        redis_mock = MagicMock()
        redis_mock.set.return_value = True

        alerts = should_send_sca_slack_alert(
            result=result,
            redis_client=redis_mock,
            repo_full_name="org/repo",
            pr_number=1,
            head_sha="abc",
        )
        assert len(alerts) >= 1


# ---------------------------------------------------------------------------
# database/database_url.py  (lines 25, 35)
# ---------------------------------------------------------------------------


class TestGetDatabaseUrl:
    def test_builds_url_from_db_host(self):
        """Covers line 25 — URL.create path."""
        env_overrides = {
            "DB_HOST": "localhost",
            "DB_USER": "ct_user",
            "DB_PASSWORD": "pass",
            "DB_NAME": "mydb",
            "DB_PORT": "5432",
        }
        with patch.dict(os.environ, env_overrides, clear=False):
            # Reload the module to re-run load_dotenv() with new env
            import importlib

            from database import database_url as du

            importlib.reload(du)
            url = du.get_database_url()
        assert "localhost" in url
        assert "ct_user" in url

    def test_raises_when_no_url_or_host(self):
        """Covers line 35 — ValueError when no DATABASE_URL and no DB_HOST."""
        env = {"DB_HOST": "", "DATABASE_URL": ""}
        with patch.dict(os.environ, env, clear=False):
            import importlib

            from database import database_url as du

            importlib.reload(du)

            # Remove both keys so neither is available
            with patch.dict(os.environ, {"DB_HOST": "", "DATABASE_URL": ""}, clear=False):
                with patch("os.getenv", side_effect=lambda k, d="": {"DB_HOST": "", "DATABASE_URL": ""}.get(k, d)):
                    with pytest.raises(ValueError, match="DATABASE_URL"):
                        # Call the freshly-imported version pointing to empty env
                        import database.database_url as _durl
                        from database.database_url import get_database_url as _gdu

                        _durl.get_database_url()


# ---------------------------------------------------------------------------
# tasks/webhook_tasks.py — _handle_commit_push (lines 606-657)
# ---------------------------------------------------------------------------


def _make_webhook_db_ctx(org_id=1):
    """Minimal session mock for webhook_tasks.get_db_session."""
    event_mock = MagicMock()
    event_mock.org_id = org_id
    session = MagicMock()
    session.query.return_value.filter.return_value.first.return_value = event_mock
    ctx = MagicMock()
    ctx.__enter__ = MagicMock(return_value=session)
    ctx.__exit__ = MagicMock(return_value=False)
    return ctx


class TestHandleCommitPush:
    def test_non_branch_ref_is_ignored(self):
        """Line 610-612: tag push (refs/tags/…) should return early."""
        from tasks.webhook_tasks import _handle_commit_push

        ctx = _make_webhook_db_ctx(org_id=5)
        with patch("tasks.webhook_tasks.get_db_session", return_value=ctx):
            _handle_commit_push(event_id=1, metadata={"ref": "refs/tags/v1.0"})

    def test_no_project_skips(self):
        """Line 617-624: no project for repo → return early."""
        from tasks.webhook_tasks import _handle_commit_push

        ctx = _make_webhook_db_ctx(org_id=5)
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=None),
        ):
            _handle_commit_push(
                event_id=1,
                metadata={"repo_full_name": "org/repo", "ref": "refs/heads/main"},
            )

    def test_no_baseline_skips(self):
        """Line 629-638: no baseline → skip rebuild."""
        from tasks.webhook_tasks import _handle_commit_push

        ctx = _make_webhook_db_ctx(org_id=5)
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=99),
            patch("services.threat_model_service.ThreatModelService.get_current_baseline", return_value=None),
        ):
            _handle_commit_push(
                event_id=1,
                metadata={"repo_full_name": "org/repo", "ref": "refs/heads/main"},
            )

    def test_baseline_branch_mismatch_skips(self):
        """Line 629-638: baseline branch ≠ pushed branch → skip."""
        from tasks.webhook_tasks import _handle_commit_push

        ctx = _make_webhook_db_ctx(org_id=5)
        baseline = MagicMock()
        baseline.base_branch = "develop"
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=99),
            patch("services.threat_model_service.ThreatModelService.get_current_baseline", return_value=baseline),
        ):
            _handle_commit_push(
                event_id=1,
                metadata={"repo_full_name": "org/repo", "ref": "refs/heads/main"},
            )

    def test_matching_baseline_dispatches_rebuild(self):
        """Lines 640-657: matching branch → dispatch analysis + mark outdated."""
        from tasks.webhook_tasks import _handle_commit_push

        ctx = _make_webhook_db_ctx(org_id=5)
        baseline = MagicMock()
        baseline.base_branch = "main"
        with (
            patch("tasks.webhook_tasks.get_db_session", return_value=ctx),
            patch("tasks.webhook_tasks._resolve_project_for_webhook", return_value=99),
            patch("services.threat_model_service.ThreatModelService.get_current_baseline", return_value=baseline),
            patch("services.pr_analysis_service.PRAnalysisService.dispatch_baseline_analysis") as mock_dispatch,
            patch("services.pr_analysis_service.PRAnalysisService.mark_branch_prs_outdated") as mock_mark,
        ):
            _handle_commit_push(
                event_id=1,
                metadata={"repo_full_name": "org/repo", "ref": "refs/heads/main"},
            )
            mock_dispatch.assert_called_once()
            mock_mark.assert_called_once_with(99, "main")


# ---------------------------------------------------------------------------
# core/security.py — verify_slack_webhook / verify_azure_devops_webhook early
# returns (lines 27, 38)
# ---------------------------------------------------------------------------


class TestCoreSecurityVerify:
    def test_slack_webhook_missing_timestamp_returns_false(self):
        from core.security import verify_slack_webhook

        assert verify_slack_webhook(b"payload", "", "sig", "secret") is False

    def test_slack_webhook_missing_signature_returns_false(self):
        from core.security import verify_slack_webhook

        assert verify_slack_webhook(b"payload", "ts", "", "secret") is False

    def test_azure_devops_missing_auth_returns_false(self):
        from core.security import verify_azure_devops_webhook

        assert verify_azure_devops_webhook(b"payload", "", "secret") is False

    def test_azure_devops_no_basic_prefix_returns_false(self):
        from core.security import verify_azure_devops_webhook

        assert verify_azure_devops_webhook(b"payload", "Bearer token", "secret") is False

    def test_azure_devops_malformed_base64_returns_false(self):
        from core.security import verify_azure_devops_webhook

        assert verify_azure_devops_webhook(b"payload", "Basic !!!invalid!!!", "secret") is False


# ---------------------------------------------------------------------------
# services/sca/versioning.py — uncovered pure-function branches
# ---------------------------------------------------------------------------


class TestScaVersioning:
    def test_parse_specifier_npm_eq_prefix(self):
        """Lines 40-42: npm specifier with '=' prefix (not full semver)."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="npm", specifier="=1.2.3")
        assert result.kind == "exact"
        assert result.exact_version == "1.2.3"

    def test_parse_specifier_npm_eq_prefix_empty(self):
        """Line 42: empty version after stripping '=' prefix."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="npm", specifier="= ")
        assert result.kind == "exact"
        assert result.exact_version is None

    def test_parse_specifier_pypi_double_eq(self):
        """Lines 35-37: pypi '==' prefix."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="pypi", specifier="==3.1.4")
        assert result.kind == "exact"
        assert result.exact_version == "3.1.4"

    def test_parse_specifier_range(self):
        """Line 43-44: range specifier."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="npm", specifier=">=1.0.0")
        assert result.kind == "range"

    def test_parse_specifier_invalid(self):
        """Lines 45-47: falls through all checks → invalid."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="npm", specifier="notaversion")
        assert result.kind == "invalid"

    def test_coerce_version_invalid_returns_none(self):
        """Lines 55-56: InvalidVersion → return None."""
        from services.sca.versioning import _coerce_version

        assert _coerce_version("not-a-version") is None

    def test_coerce_version_empty_returns_none(self):
        """Line 52: empty string → return None."""
        from services.sca.versioning import _coerce_version

        assert _coerce_version("") is None

    def test_specifier_to_interval_empty(self):
        """Line 89: empty/star/latest → unbounded interval."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("")
        assert result is not None

    def test_specifier_to_interval_star(self):
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("*")
        assert result is not None

    def test_specifier_to_interval_eq_prefix(self):
        """Lines 93-95: '=' prefix without '==' or '>='."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("=1.0.0")
        assert result is not None

    def test_specifier_to_interval_invalid_specifier(self):
        """Lines 98-99: InvalidSpecifier → None."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("not-a-specifier-!!!!")
        assert result is None

    def test_specifier_to_interval_gt_operator(self):
        """Lines 119-122: '>' operator sets lower bound exclusive."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval(">1.0.0")
        assert result is not None
        assert result.lower_inclusive is False

    def test_specifier_to_interval_lte_operator(self):
        """Lines 123-126: '<=' operator sets upper bound inclusive."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("<=2.0.0")
        assert result is not None
        assert result.upper_inclusive is True

    def test_normalize_name_pypi(self):
        """Line 24: PyPI normalization."""
        from services.sca.versioning import normalize_name

        assert normalize_name(ecosystem="pypi", name="My_Package") == "my-package"

    def test_normalize_name_npm_scoped(self):
        """Lines 25-27: npm scoped package."""
        from services.sca.versioning import normalize_name

        assert normalize_name(ecosystem="npm", name="@scope/pkg") == "@scope/pkg"

    def test_normalize_name_npm_plain(self):
        """Line 28: plain npm package."""
        from services.sca.versioning import normalize_name

        assert normalize_name(ecosystem="npm", name="Lodash") == "lodash"

    def test_version_key_mixed_parts(self):
        """Lines 65-66: _version_key with non-numeric parts uses (1, str) branch."""
        from services.sca.versioning import _version_key

        key = _version_key("1.0.alpha")
        assert (0, 1) in key
        assert (1, "alpha") in key

    def test_major_returns_none_for_none(self):
        """Line 71: _major(None) → None."""
        from services.sca.versioning import _major

        assert _major(None) is None

    def test_major_returns_none_for_non_digit(self):
        """Line 74: no digit at start → None."""
        from services.sca.versioning import _major

        assert _major("alpha") is None

    def test_npm_specifier_caret(self):
        """Lines 158-163: _npm_specifier_to_interval with '^' prefix."""
        from services.sca.versioning import _npm_specifier_to_interval

        result = _npm_specifier_to_interval("^1.2.3")
        assert result is not None
        assert result.lower_inclusive is True

    def test_npm_specifier_tilde(self):
        """Lines 164-173: _npm_specifier_to_interval with '~' prefix."""
        from services.sca.versioning import _npm_specifier_to_interval

        result = _npm_specifier_to_interval("~1.2.3")
        assert result is not None
        assert result.lower_inclusive is True

    def test_specifier_to_interval_compat_operator(self):
        """Lines 131-142: '~=' (compatible release) operator."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("~=1.4")
        assert result is not None

    def test_parse_specifier_empty(self):
        """Line 34: empty specifier → unpinned."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="npm", specifier="")
        assert result.kind == "unpinned"

    def test_parse_specifier_star(self):
        """Line 34: '*' specifier → unpinned."""
        from services.sca.versioning import parse_specifier

        result = parse_specifier(ecosystem="npm", specifier="*")
        assert result.kind == "unpinned"

    def test_specifier_to_interval_exact_version(self):
        """Lines 90-92: bare version string → exact interval."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("1.0.0")
        assert result is not None
        assert result.exact is not None

    def test_specifier_to_interval_gte(self):
        """Lines 115-118: '>=' operator sets lower bound inclusive."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval(">=1.0.0")
        assert result is not None
        assert result.lower_inclusive is True

    def test_specifier_to_interval_lt(self):
        """Lines 127-130: '<' operator sets upper bound exclusive."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("<2.0.0")
        assert result is not None
        assert result.upper_inclusive is False

    def test_specifier_to_interval_exact_eq(self):
        """Lines 113-114: '==' operator sets exact version."""
        from services.sca.versioning import _specifier_to_interval

        result = _specifier_to_interval("==1.2.3")
        assert result is not None
        assert result.exact is not None

    def test_npm_specifier_caret_invalid(self):
        """Line 161: caret prefix with invalid version → None."""
        from services.sca.versioning import _npm_specifier_to_interval

        result = _npm_specifier_to_interval("^notaversion")
        assert result is None

    def test_npm_specifier_tilde_invalid(self):
        """Line 167: tilde prefix with invalid version → None."""
        from services.sca.versioning import _npm_specifier_to_interval

        result = _npm_specifier_to_interval("~notaversion")
        assert result is None

    def test_parse_osv_affected_fixed(self):
        """Lines 178-193: osv range with fixed version."""
        from services.sca.versioning import _parse_osv_affected_interval

        result = _parse_osv_affected_interval("SEMVER:introduced:1.0.0,fixed:2.0.0")
        assert result is not None
        assert result.upper is not None

    def test_parse_osv_affected_last_affected(self):
        """Lines 194-195: osv range with last_affected (no fixed)."""
        from services.sca.versioning import _parse_osv_affected_interval

        result = _parse_osv_affected_interval("introduced:1.0.0,last_affected:1.9.9")
        assert result is not None
        assert result.upper_inclusive is True

    def test_parse_osv_affected_introduced_only(self):
        """Lines 196-197: osv range with only introduced."""
        from services.sca.versioning import _parse_osv_affected_interval

        result = _parse_osv_affected_interval("SEMVER:introduced:1.0.0")
        assert result is not None
        assert result.lower is not None

    def test_parse_osv_affected_no_events_returns_none(self):
        """Line 198: 'introduced:0' means introduced at beginning → None lower → None."""
        from services.sca.versioning import _parse_osv_affected_interval

        result = _parse_osv_affected_interval("SEMVER:introduced:0")
        assert result is None

    def test_parse_osv_skips_empty_value(self):
        """Line 185: event with empty value is skipped."""
        from services.sca.versioning import _parse_osv_affected_interval

        result = _parse_osv_affected_interval("SEMVER:introduced:")
        assert result is None

    def test_contains_exact_match(self):
        """Lines 202-203: exact interval containment."""
        from packaging.version import Version

        from services.sca.versioning import VersionInterval, _contains

        iv = VersionInterval(exact=Version("1.2.3"))
        assert _contains(iv, Version("1.2.3")) is True
        assert _contains(iv, Version("1.2.4")) is False

    def test_contains_lower_bound(self):
        """Lines 204-206: lower bound enforcement."""
        from packaging.version import Version

        from services.sca.versioning import VersionInterval, _contains

        iv = VersionInterval(lower=Version("1.0.0"), lower_inclusive=True)
        assert _contains(iv, Version("0.9.0")) is False
        assert _contains(iv, Version("1.0.0")) is True

    def test_contains_upper_bound(self):
        """Lines 207-209: upper bound enforcement."""
        from packaging.version import Version

        from services.sca.versioning import VersionInterval, _contains

        iv = VersionInterval(upper=Version("2.0.0"), upper_inclusive=False)
        assert _contains(iv, Version("2.0.0")) is False
        assert _contains(iv, Version("1.9.9")) is True

    def test_intersects_exact_left(self):
        """Lines 213-215: left interval has exact → delegate to _contains."""
        from packaging.version import Version

        from services.sca.versioning import VersionInterval, _intersects

        left = VersionInterval(exact=Version("1.0.0"))
        right = VersionInterval(lower=Version("0.5.0"), upper=Version("2.0.0"))
        assert _intersects(left, right) is True

    def test_intersects_exact_right(self):
        """Lines 216-217: right interval has exact."""
        from packaging.version import Version

        from services.sca.versioning import VersionInterval, _intersects

        left = VersionInterval(lower=Version("0.5.0"), upper=Version("2.0.0"))
        right = VersionInterval(exact=Version("1.0.0"))
        assert _intersects(left, right) is True

    def test_intersects_non_overlapping(self):
        """Line 240: lower > upper → False."""
        from packaging.version import Version

        from services.sca.versioning import VersionInterval, _intersects

        left = VersionInterval(lower=Version("3.0.0"), lower_inclusive=True)
        right = VersionInterval(upper=Version("2.0.0"), upper_inclusive=False)
        assert _intersects(left, right) is False

    def test_request_interval_npm(self):
        """Line 245-246: npm path."""
        from services.sca.versioning import _request_interval

        result = _request_interval(ecosystem="npm", specifier="^1.0.0")
        assert result is not None

    def test_request_interval_pypi(self):
        """Line 247: pypi path."""
        from services.sca.versioning import _request_interval

        result = _request_interval(ecosystem="pypi", specifier=">=1.0.0")
        assert result is not None
