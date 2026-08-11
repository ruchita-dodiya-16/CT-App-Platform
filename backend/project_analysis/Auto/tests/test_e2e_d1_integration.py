"""End-to-end integration tests with fakes — SARIF → ingest → engine → orchestrator."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.ops import get_autofix_health, get_metrics_snapshot
from project_analysis.Auto.orchestration.budget import BudgetManager
from project_analysis.Auto.orchestration.cancellation import CancellationToken
from project_analysis.Auto.orchestration.config import OrchestrationPolicy
from project_analysis.Auto.orchestration.orchestrator import AutoFixOrchestrator

_FIXTURES = Path(__file__).resolve().parent.parent / "ingest" / "tests" / "fixtures"


def _make_engine(project_id: int = 99, dry_run: bool = True, **kwargs) -> AutoFixEngine:
    """Helper: create an engine with AI disabled and dry_run forced via env."""
    env_patches = {"AUTOFIX_DRY_RUN": "1" if dry_run else "0"}
    with patch.dict(os.environ, env_patches):
        return AutoFixEngine(project_id=project_id, enable_ai_reasoner=False, **kwargs)


def _make_policy(**overrides) -> OrchestrationPolicy:
    defaults = dict(
        max_concurrent_findings=2,
        max_prs_per_minute=10,
        max_llm_cost_usd=0.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    defaults.update(overrides)
    return OrchestrationPolicy(**defaults)


def _legacy_finding(title: str = "Hardcoded secret", **extra) -> dict:
    base = {
        "id": "legacy_1",
        "title": title,
        "severity": "HIGH",
        "threat_description": "A secret was found in source code.",
        "description": "A secret was found in source code.",
        "fix": "Remove the secret.",
        "locations": [{"file": "app.py", "repo": "test/repo"}],
        "archetype": "secret_exposure",
        "category": "security",
    }
    base.update(extra)
    return base


# ── Legacy threat-model compat ───────────────────────────────────────


class TestLegacyThreatModelCompat:
    def test_legacy_finding_through_engine_dry_run(self):
        engine = _make_engine(dry_run=True)
        result = engine.run({"findings": [_legacy_finding()]})
        assert result["total_findings"] == 1
        assert len(result["autofix_results"]) == 1

    def test_result_has_required_keys(self):
        engine = _make_engine(dry_run=True)
        result = engine.run({"findings": [_legacy_finding()]})
        r = result["autofix_results"][0]
        assert "tier" in r
        assert "pattern_id" in r
        assert "validation_results" in r


# ── SARIF to engine flow ─────────────────────────────────────────────


class TestSarifToEngineFlow:
    def test_parse_and_adapt_sarif(self):
        sarif_path = _FIXTURES / "semgrep.sarif.json"
        if not sarif_path.is_file():
            pytest.skip("semgrep SARIF fixture not available")
        from project_analysis.Auto.ingest.normalizer import parse_findings, to_engine_finding

        findings = parse_findings(sarif_path, repo="test/repo")
        assert len(findings) > 0
        adapted = to_engine_finding(findings[0])
        assert "id" in adapted
        assert "title" in adapted

    def test_sarif_finding_through_engine(self):
        sarif_path = _FIXTURES / "semgrep.sarif.json"
        if not sarif_path.is_file():
            pytest.skip("semgrep SARIF fixture not available")
        from project_analysis.Auto.ingest.normalizer import parse_findings, to_engine_finding

        findings = parse_findings(sarif_path, repo="test/repo")
        adapted = to_engine_finding(findings[0])
        engine = _make_engine(dry_run=True)
        result, stages = engine._process_finding_staged(adapted, 0)
        assert result.finding_id
        assert len(stages) > 0


# ── Tier 1 dry-run happy path ────────────────────────────────────────


class TestTier1DryRun:
    def test_hardcoded_secret_dry_run(self, tmp_path):
        source = tmp_path / "secret.py"
        source.write_text('API_KEY = "sk_live_hardcoded_value_1234"\n', encoding="utf-8")

        finding = _legacy_finding(
            id="hs_1",
            title="Hardcoded API key",
            locations=[{"file": str(source)}],
        )
        engine = _make_engine(dry_run=True)
        engine.run({"findings": [finding]})
        content_after = source.read_text(encoding="utf-8")
        assert "sk_live_hardcoded_value_1234" in content_after

    def test_dry_run_result_is_simulated_or_no_fix(self):
        engine = _make_engine(dry_run=True)
        result = engine.run({"findings": [_legacy_finding()]})
        r = result["autofix_results"][0]
        assert r["strategy"] in (
            "tier1_dry_run_simulated",
            "source_unavailable",
            "no_pattern_match",
            "pattern_language_mismatch",
            "intent_bounds_invalid",
        ) or r["tier"] in ("TIER_2", "TIER_3")


# ── Tier 1 apply with fake git/PR ───────────────────────────────────


class TestTier1ApplyFakeGit:
    def test_apply_attempts_git_and_pr(self, tmp_path, monkeypatch):
        source = tmp_path / "app.py"
        source.write_text('PASSWORD = "hunter2"\n', encoding="utf-8")
        (tmp_path / ".git").mkdir()

        finding = _legacy_finding(
            id="apply_1",
            title="Hardcoded password",
            locations=[{"file": str(source)}],
        )

        git_mock = MagicMock()
        git_mock.is_clean.return_value = MagicMock(success=True)
        git_mock.create_branch.return_value = MagicMock(success=True)
        git_mock.stage_changes.return_value = MagicMock(success=True)
        git_mock.commit.return_value = MagicMock(success=True)
        git_mock.push.return_value = MagicMock(success=True)

        pr_mock = MagicMock()
        pr_mock.get_existing_pr_url.return_value = None
        pr_mock.create_pr.return_value = MagicMock(
            success=True, url="https://github.com/test/pr/1", pr_number=1, head_sha="abc123"
        )

        monkeypatch.setattr(
            "project_analysis.Auto.engine.AutoFixEngine._detect_repo_root",
            staticmethod(lambda _f: tmp_path),
        )
        monkeypatch.setattr("project_analysis.Auto.engine.GitManager", lambda **kw: git_mock)
        monkeypatch.setattr("project_analysis.Auto.engine.PRCreator", lambda **kw: pr_mock)

        engine = _make_engine(dry_run=False)
        engine.run({"findings": [finding]})

    def test_apply_monkeypatch_detect_repo(self, tmp_path, monkeypatch):
        (tmp_path / ".git").mkdir()
        monkeypatch.setattr(
            "project_analysis.Auto.engine.AutoFixEngine._detect_repo_root",
            staticmethod(lambda _f: tmp_path),
        )
        engine = _make_engine(dry_run=True)
        assert engine._detect_repo_root(tmp_path / "file.py") == tmp_path


# ── Budget block E2E ─────────────────────────────────────────────────


class TestBudgetBlockE2E:
    def test_zero_pr_budget_blocks(self):
        policy = _make_policy(max_prs_per_minute=0)
        budget = BudgetManager(policy)
        bd = budget.check_pr_budget_sync()
        assert bd.allowed is False

    def test_orchestrator_with_zero_budget(self):
        policy = _make_policy(max_prs_per_minute=0)
        engine = _make_engine(dry_run=True)
        budget = BudgetManager(policy)
        orch = AutoFixOrchestrator(engine, policy=policy, budget=budget)
        results = asyncio.run(orch.run_findings([_legacy_finding()]))
        assert len(results) == 1


# ── Cancellation E2E ─────────────────────────────────────────────────


class TestCancellationE2E:
    def test_pre_cancelled_token(self):
        policy = _make_policy()
        engine = _make_engine(dry_run=True)
        token = CancellationToken()
        token.cancel()
        orch = AutoFixOrchestrator(engine, policy=policy, cancellation=token)
        results = asyncio.run(orch.run_findings([_legacy_finding()]))
        assert len(results) == 1
        assert results[0].cancelled is True
        assert results[0].final_status == "cancelled"


# ── Secret redaction E2E ─────────────────────────────────────────────


class TestSecretRedactionE2E:
    def test_finding_with_secret_evidence_redacted(self):
        finding = _legacy_finding(
            threat_description="Token ghs_secret_abc was leaked",
        )
        engine = _make_engine(dry_run=True)
        engine.run({"findings": [finding]})
        health = get_autofix_health()
        health_str = json.dumps(health)
        assert "ghs_secret_abc" not in health_str

    def test_metrics_snapshot_has_no_secrets(self):
        snap = get_metrics_snapshot()
        snap_str = json.dumps(snap)
        assert "ghs_" not in snap_str
        assert "Bearer" not in snap_str


# ── Concurrent findings ──────────────────────────────────────────────


class TestConcurrentFindings:
    def test_three_findings_all_returned(self):
        policy = _make_policy(max_concurrent_findings=3)
        engine = _make_engine(dry_run=True)
        findings = [
            _legacy_finding(id="f1"),
            _legacy_finding(id="f2"),
            _legacy_finding(id="f3"),
        ]
        orch = AutoFixOrchestrator(engine, policy=policy)
        results = asyncio.run(orch.run_findings(findings))
        assert len(results) == 3


# ── AutoFixResult backward compatibility ─────────────────────────────


class TestAutoFixResultCompat:
    def test_result_dict_has_all_keys(self):
        from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults

        result = AutoFixResult(
            finding_id="compat_1",
            pattern_id="test_pat",
            tier=Tier.TIER_1,
            patch="--- a\n+++ b\n",
            confidence=0.95,
            validation_results=ValidationResults(
                syntax="pass",
                static="pass",
                semantic="pass",
                safe=True,
            ),
            strategy="test",
            metadata={"key": "value"},
        )
        d = result.to_dict()
        for key in (
            "finding_id",
            "pattern_id",
            "tier",
            "patch",
            "confidence",
            "validation_results",
            "strategy",
            "metadata",
            "tier_reason",
        ):
            assert key in d, f"Missing required key: {key}"

    def test_to_dict_is_json_serializable(self):
        from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults

        result = AutoFixResult(
            finding_id="ser_1",
            pattern_id="p",
            tier=Tier.TIER_2,
            patch="",
            confidence=0.5,
            validation_results=ValidationResults(
                syntax="pass",
                static="fail",
                semantic="pass",
                safe=False,
            ),
            strategy="test",
            metadata={"nested": {"list": [1, 2, 3]}},
            exploit_context={"type": "injection"},
            fix_intent={"action": "sanitize"},
            exploit_validation={"status": "pass"},
            tier_reason=("reason_a", "reason_b"),
        )
        serialized = json.dumps(result.to_dict())
        assert isinstance(serialized, str)
