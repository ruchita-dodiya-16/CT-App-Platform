"""Tests for TypeScript/JavaScript syntax validation.

Key invariants verified:
- TypeScript (.ts/.tsx) files are NEVER validated with node --check.
- tsc is used when available; tool_unavailable is returned when not.
- A definitive TS1xxx syntax error → "fail".
- JavaScript uses node --check; missing node → tool_unavailable.
- tool_unavailable → Tier 2 (not Tier 3) in the policy evaluator.
"""

from __future__ import annotations

import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.validators.syntax import (
    _run_node_syntax_check,
    _run_typescript_check,
    run_syntax_validation,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _node_check_was_called(mock_run: MagicMock) -> bool:
    """Return True if subprocess.run was called with node --check."""
    for call in mock_run.call_args_list:
        args = call[0][0] if call[0] else call[1].get("args", [])
        if isinstance(args, list):
            cmd_str = " ".join(str(a) for a in args)
        else:
            cmd_str = str(args)
        if "node" in cmd_str and "--check" in cmd_str:
            return True
    return False


# ---------------------------------------------------------------------------
# TypeScript: never use node --check
# ---------------------------------------------------------------------------


class TestTypeScriptNeverUsesNodeCheck:
    """node --check must never be called for .ts or .tsx content."""

    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_ts_does_not_call_node_check(self, mock_which, mock_run):
        """Valid TypeScript is validated with tsc, never node --check."""
        # Make 'node' available but tsc not — so we can verify node --check is skipped.
        def which_side(binary):
            return f"/usr/bin/{binary}" if binary in ("pnpm", "npm", "yarn", "npx") else None

        mock_which.side_effect = which_side
        # tsc returns success
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

        valid_ts = "const greet = (name: string): string => `Hello, ${name}!`;"
        result = run_syntax_validation("typescript", valid_ts)

        assert not _node_check_was_called(mock_run), "node --check must not be invoked for TypeScript"
        assert result in ("pass", "tool_unavailable"), f"Unexpected result: {result}"

    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_tsx_does_not_call_node_check(self, mock_which, mock_run):
        """TSX files are never validated with node --check."""
        mock_which.side_effect = lambda b: "/usr/bin/npx" if b == "npx" else None
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

        valid_tsx = "export const Comp = (): JSX.Element => <div>Hello</div>;"
        result = run_syntax_validation("tsx", valid_tsx)

        assert not _node_check_was_called(mock_run)
        assert result in ("pass", "tool_unavailable")

    @patch("project_analysis.Auto.validators.syntax.shutil.which", return_value=None)
    def test_no_tsc_returns_tool_unavailable(self, _mock_which):
        """When no package manager or tsc is available, return tool_unavailable."""
        result = run_syntax_validation("typescript", "const x: number = 1;")
        assert result == "tool_unavailable"

    @patch("project_analysis.Auto.validators.syntax.shutil.which", return_value=None)
    def test_tsx_no_tsc_returns_tool_unavailable(self, _mock_which):
        result = run_syntax_validation("tsx", "<div />")
        assert result == "tool_unavailable"


# ---------------------------------------------------------------------------
# TypeScript: tsc used when available
# ---------------------------------------------------------------------------


class TestTypeScriptUsesTsc:
    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_valid_ts_returns_pass_when_tsc_available(self, mock_which, mock_run):
        """Valid TypeScript code returns 'pass' when tsc is available."""
        mock_which.side_effect = lambda b: "/usr/bin/npx" if b == "npx" else None
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

        code = "function add(a: number, b: number): number { return a + b; }"
        result = _run_typescript_check(code, extension=".ts")

        assert result == "pass"
        # Verify tsc (not node --check) was called.
        assert not _node_check_was_called(mock_run)
        assert mock_run.called

    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_tsc_syntax_error_returns_fail(self, mock_which, mock_run):
        """tsc reporting a TS1xxx code returns 'fail'."""
        mock_which.side_effect = lambda b: "/usr/bin/npx" if b == "npx" else None
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="error TS1005: ';' expected.",
            stderr="",
        )

        broken_ts = "function foo( { return; }"
        result = _run_typescript_check(broken_ts, extension=".ts")
        assert result == "fail"

    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_tsc_type_error_not_fail(self, mock_which, mock_run):
        """Type errors (TS2xxx) in isolation mode must not cause 'fail'."""
        mock_which.side_effect = lambda b: "/usr/bin/npx" if b == "npx" else None
        # TS2304 = cannot find name — a type error, not a syntax error.
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="error TS2304: Cannot find name 'foo'.",
            stderr="",
        )

        code = "const x: Foo = new Foo();"
        result = _run_typescript_check(code, extension=".ts")
        # Type errors in isolation mode must not block — treated as pass.
        assert result == "pass"

    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_pnpm_preferred_over_npx(self, mock_which, mock_run):
        """pnpm exec tsc is tried before npm/yarn/npx."""
        # Only pnpm is available.
        mock_which.side_effect = lambda b: "/usr/bin/pnpm" if b == "pnpm" else None
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

        _run_typescript_check("const x = 1;", extension=".ts")

        first_cmd = mock_run.call_args_list[0][0][0]
        assert first_cmd[0] == "pnpm"


# ---------------------------------------------------------------------------
# JavaScript: node --check is used
# ---------------------------------------------------------------------------


class TestJavaScriptUsesNodeCheck:
    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_js_uses_node_check(self, mock_which, mock_run):
        mock_which.side_effect = lambda b: "/usr/bin/node" if b == "node" else None
        mock_run.return_value = MagicMock(returncode=0, stdout="", stderr="")

        result = run_syntax_validation("javascript", "const x = 1;")
        assert result == "pass"
        assert _node_check_was_called(mock_run)

    @patch("project_analysis.Auto.validators.syntax.shutil.which", return_value=None)
    def test_js_missing_node_returns_tool_unavailable(self, _):
        result = _run_node_syntax_check("const x = 1;")
        assert result == "tool_unavailable"

    @patch("project_analysis.Auto.validators.syntax.subprocess.run")
    @patch("project_analysis.Auto.validators.syntax.shutil.which")
    def test_js_syntax_error_returns_fail(self, mock_which, mock_run):
        mock_which.side_effect = lambda b: "/usr/bin/node" if b == "node" else None
        mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="SyntaxError")

        result = _run_node_syntax_check("const x = {")
        assert result == "fail"


# ---------------------------------------------------------------------------
# Evaluator: tool_unavailable → Tier 2 (not Tier 3)
# ---------------------------------------------------------------------------


class TestToolUnavailableDowngradesToTier2:
    def _make_validation_summary(self, syntax_status: str):
        """Build a minimal ValidationSummary with the given syntax status."""
        from project_analysis.Auto.models import ValidationResults
        from project_analysis.Auto.policy.contracts import ValidationSummary

        vr = ValidationResults(
            syntax=syntax_status,
            static="pass",
            semantic="pass",
            safe=True,
        )
        return ValidationSummary.from_validation_results(vr)

    def _make_candidate(self, validation_summary):
        """Build a minimal FixCandidateSummary for the evaluator."""
        from project_analysis.Auto.policy.contracts import FixCandidateSummary

        return FixCandidateSummary(
            source="deterministic",
            diff_changed_lines=10,
            files_touched=1,
            metadata={"has_patch": True},
        )

    def _make_evidence(self):
        from project_analysis.Auto.policy.contracts import EvidenceSummary
        return EvidenceSummary()

    def _make_confidence(self, score: float = 0.80):
        from project_analysis.Auto.policy.contracts import ConfidenceDecision
        return ConfidenceDecision(score=score, base_score=score)

    def test_tool_unavailable_syntax_capped_at_tier2(self):
        """syntax=tool_unavailable produces Tier-2, not Tier-3."""
        from project_analysis.Auto.policy.contracts import ValidationSummary
        from project_analysis.Auto.models import ValidationResults
        from project_analysis.Auto.policy.evaluator import assign_tier_v2

        vr = ValidationResults(syntax="tool_unavailable", static="pass", semantic="pass", safe=True)
        vs = ValidationSummary.from_validation_results(vr)
        candidate = self._make_candidate(vs)

        decision = assign_tier_v2(
            candidate=candidate,
            validation=vs,
            evidence=self._make_evidence(),
            confidence=self._make_confidence(),
        )
        assert decision.tier != "TIER_3", (
            f"tool_unavailable should NOT produce Tier 3 — got {decision.tier}: {decision.reasons}"
        )
        assert decision.tier == "TIER_2"
        assert any("tool_unavailable" in r for r in decision.reasons)

    def test_syntax_fail_produces_tier3(self):
        """syntax=fail (real failure) must still produce Tier-3."""
        from project_analysis.Auto.policy.contracts import ValidationSummary
        from project_analysis.Auto.models import ValidationResults
        from project_analysis.Auto.policy.evaluator import assign_tier_v2

        vr = ValidationResults(syntax="fail", static="pass", semantic="pass", safe=True)
        vs = ValidationSummary.from_validation_results(vr)
        candidate = self._make_candidate(vs)

        decision = assign_tier_v2(
            candidate=candidate,
            validation=vs,
            evidence=self._make_evidence(),
            confidence=self._make_confidence(0.30),
        )
        assert decision.tier == "TIER_3"

    def test_validation_results_passed_with_tool_unavailable(self):
        """ValidationResults.passed returns True for tool_unavailable (soft pass)."""
        from project_analysis.Auto.models import ValidationResults

        vr = ValidationResults(syntax="tool_unavailable", static="pass", semantic="pass", safe=True)
        assert vr.passed is True

    def test_validation_results_not_passed_with_syntax_fail(self):
        """ValidationResults.passed returns False for syntax=fail."""
        from project_analysis.Auto.models import ValidationResults

        vr = ValidationResults(syntax="fail", static="pass", semantic="pass", safe=True)
        assert vr.passed is False
