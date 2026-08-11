"""Automated production-readiness checks for AutoFix.

Scans source code, verifies serialization contracts, validates safe defaults,
confirms watchdog safety invariants, and ensures removed env vars stay removed.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.github.errors import GitHubCredentialUnavailableError
from project_analysis.Auto.github.models import PullRequestInfo
from project_analysis.Auto.ingest.models import UnifiedFinding
from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults
from project_analysis.Auto.ops import get_autofix_health
from project_analysis.Auto.ops.rbac import AutoFixApprovalPolicy, can_approve_tier2_apply, set_policy
from project_analysis.Auto.orchestration.models import StageResult, StageStatus
from project_analysis.Auto.watchdog.auto_revert import _AUTOFIX_BRANCH_RE
from project_analysis.Auto.watchdog.models import (
    MonitorResult,
    MonitorStatus,
    WatchdogDecision,
    WatchdogPolicy,
    WatchdogVerdict,
    WatchdogWindow,
)

_AUTO_ROOT = Path(__file__).resolve().parent.parent


def _collect_py_files(*subdirs: str) -> list[Path]:
    """Collect all .py files under the given subdirectories of Auto/."""
    files: list[Path] = []
    for sub in subdirs:
        target = _AUTO_ROOT / sub
        if target.is_dir():
            files.extend(target.rglob("*.py"))
        elif target.is_file() and target.suffix == ".py":
            files.append(target)
    if not subdirs:
        files.extend(p for p in _AUTO_ROOT.rglob("*.py") if "test" not in p.parts)
    return files


# ── No API routes ────────────────────────────────────────────────────


class TestNoAPIRoutes:
    _route_pattern = re.compile(r"@(?:app\.route|router\.\w+|api_view)")

    def test_no_routes_in_auto_source(self):
        violations = []
        for py in _collect_py_files():
            content = py.read_text(encoding="utf-8", errors="replace")
            if self._route_pattern.search(content):
                violations.append(py.relative_to(_AUTO_ROOT))
        assert violations == [], f"API routes found in: {violations}"

    def test_no_routes_in_test_files(self):
        test_dir = _AUTO_ROOT / "tests"
        if not test_dir.is_dir():
            pytest.skip("tests directory not found")
        for py in test_dir.rglob("*.py"):
            content = py.read_text(encoding="utf-8", errors="replace")
            assert not self._route_pattern.search(content), (
                f"Route decorator in test file: {py.relative_to(_AUTO_ROOT)}"
            )


# ── No gh CLI for remote ops ─────────────────────────────────────────


class TestNoGhCLI:
    _gh_pattern = re.compile(r'["\']gh\s+(?:pr|api|issue)\b')

    def test_no_gh_cli_in_github_module(self):
        violations = []
        for py in _collect_py_files("github"):
            content = py.read_text(encoding="utf-8", errors="replace")
            if self._gh_pattern.search(content):
                violations.append(py.relative_to(_AUTO_ROOT))
        assert violations == [], f"gh CLI usage in github/: {violations}"

    def test_no_gh_cli_in_watchdog_module(self):
        violations = []
        for py in _collect_py_files("watchdog"):
            content = py.read_text(encoding="utf-8", errors="replace")
            if self._gh_pattern.search(content):
                violations.append(py.relative_to(_AUTO_ROOT))
        assert violations == [], f"gh CLI usage in watchdog/: {violations}"


# ── No manual token instructions ─────────────────────────────────────


class TestNoManualTokenInstructions:
    def test_error_messages_no_github_token_env(self):
        errors_path = _AUTO_ROOT / "github" / "errors.py"
        content = errors_path.read_text(encoding="utf-8")
        for forbidden in ("GITHUB_TOKEN", "GH_TOKEN"):
            assert forbidden not in content, f"errors.py must not reference {forbidden}"

    def test_credential_error_says_settings_integrations(self):
        err = GitHubCredentialUnavailableError(org_id=42)
        msg = str(err)
        assert "Settings > Integrations" in msg
        assert "GITHUB_TOKEN" not in msg


# ── Serialization checks ─────────────────────────────────────────────


class TestSerialization:
    def test_unified_finding_accessible(self):
        f = UnifiedFinding(
            id="test-1",
            source="semgrep",
            source_format="sarif",
            title="Test finding",
            description="A test",
            severity="high",
            normalized_severity="HIGH",
        )
        assert f.id == "test-1"
        assert f.source == "semgrep"

    def test_stage_result_serializable(self):
        sr = StageResult(stage_name="classify", status=StageStatus.SUCCEEDED)
        d = sr.to_dict()
        json.dumps(d)

    def test_autofix_result_metadata_serializable(self):
        r = AutoFixResult(
            finding_id="s1",
            pattern_id="p1",
            tier=Tier.TIER_1,
            patch="diff",
            confidence=0.9,
            validation_results=ValidationResults(
                syntax="pass",
                static="pass",
                semantic="pass",
                safe=True,
            ),
            strategy="test",
            metadata={"nested": {"list": [1, "two", 3.0]}},
        )
        json.dumps(r.to_dict())

    def test_pull_request_info_serializable(self):
        pr = PullRequestInfo(
            number=42,
            url="https://github.com/org/repo/pull/42",
            head_sha="abc123",
            head_branch="autofix/test",
            base_branch="main",
        )
        d = pr.to_safe_dict()
        json.dumps(d)

    def test_watchdog_window_serializable(self):
        w = WatchdogWindow(pr_number=1, head_sha="sha", branch="autofix/x")
        json.dumps(w.to_dict())

    def test_monitor_result_serializable(self):
        mr = MonitorResult(
            monitor_name="ci_status",
            status=MonitorStatus.GREEN,
            detail="All checks passed",
        )
        json.dumps(mr.to_dict())

    def test_watchdog_verdict_serializable(self):
        v = WatchdogVerdict(
            window_id="w1",
            decision=WatchdogDecision.MARK_MERGEABLE,
            results=(MonitorResult(monitor_name="ci", status=MonitorStatus.GREEN),),
            reason="all green",
        )
        json.dumps(v.to_dict())

    def test_autofix_health_serializable(self):
        h = get_autofix_health()
        json.dumps(h)


# ── Safe defaults ────────────────────────────────────────────────────


class TestSafeDefaults:
    def test_engine_dry_run_default_false(self, monkeypatch):
        monkeypatch.delenv("AUTOFIX_DRY_RUN", raising=False)
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        assert engine.dry_run is False

    def test_watchdog_policy_dry_run_default_true(self):
        p = WatchdogPolicy()
        assert p.dry_run is True

    def test_rbac_default_denies_when_enabled(self, monkeypatch):
        monkeypatch.setenv("AUTOFIX_ENABLE_TIER2_RBAC", "1")
        set_policy(AutoFixApprovalPolicy())
        result = can_approve_tier2_apply("any_user", "any_finding")
        assert result.allowed is False

    def test_auto_revert_dry_run_default_false(self):
        from project_analysis.Auto.watchdog.auto_revert import AutoRevert
        from project_analysis.Auto.watchdog.persistence import InMemoryWatchdogPersistence

        ar = AutoRevert(None, InMemoryWatchdogPersistence(), dry_run=False)
        assert ar._dry_run is False
        ar_explicit = AutoRevert(None, InMemoryWatchdogPersistence())
        assert ar_explicit._dry_run is False


# ── Watchdog safety ──────────────────────────────────────────────────


class TestWatchdogSafety:
    def test_no_decision_contains_merge(self):
        for decision in WatchdogDecision:
            assert "merge" not in decision.value.lower() or decision == WatchdogDecision.MARK_MERGEABLE

    def test_mark_mergeable_is_label_only(self):
        assert WatchdogDecision.MARK_MERGEABLE.value == "mark_mergeable"
        assert "auto" not in WatchdogDecision.MARK_MERGEABLE.value.lower()

    def test_auto_revert_branch_regex_only_matches_autofix(self):
        assert _AUTOFIX_BRANCH_RE.match("autofix/finding_1")
        assert _AUTOFIX_BRANCH_RE.match("autofix/hs-123")
        assert not _AUTOFIX_BRANCH_RE.match("feature/new-thing")
        assert not _AUTOFIX_BRANCH_RE.match("main")
        assert not _AUTOFIX_BRANCH_RE.match("hotfix/urgent")


# ── Removed env vars confirmed gone ──────────────────────────────────


class TestRemovedEnvVars:
    def test_engine_has_no_removed_attributes(self):
        engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
        removed = [
            "max_prs_per_run",
            "enable_auto_apply",
            "enable_pr",
            "auto_apply_approved_tier2",
            "_prs_created_this_run",
        ]
        for attr in removed:
            assert not hasattr(engine, attr), f"AutoFixEngine still has removed attribute: {attr}"
