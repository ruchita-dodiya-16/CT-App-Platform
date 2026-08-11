"""Tests for D1-T2 AutoFix orchestration (policy, budget, stages, orchestrator)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults
from project_analysis.Auto.orchestration.budget import BudgetManager
from project_analysis.Auto.orchestration.cancellation import CancellationToken
from project_analysis.Auto.orchestration.config import OrchestrationConfigError, OrchestrationPolicy
from project_analysis.Auto.orchestration.evidence import EvidenceProvider
from project_analysis.Auto.orchestration.models import EvidenceSummary, OrchestratedResult, StageStatus
from project_analysis.Auto.orchestration.orchestrator import AutoFixOrchestrator


def _finding(file_path: str) -> dict:
    return {
        "id": "f1",
        "title": "Hardcoded JWT Secret Key",
        "threat_description": "sample",
        "categories": ["misconfiguration"],
        "archetype": "runtime_exposure_mismatch",
        "severity": "high",
        "confidence": 0.9,
        "locations": [{"repo": "sample", "file": file_path, "lines": "1-1", "role": "api"}],
        "evidence": 'SECRET_KEY = "hardcoded"',
        "attack": {"entry": "api", "path": [], "sink": "handler"},
        "exploit": "sample",
        "impact": "sample",
        "fix": "Move to environment variable",
    }


def test_orchestration_policy_rejects_zero_concurrency(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_MAX_CONCURRENT", "0")
    with pytest.raises(OrchestrationConfigError, match="AUTOFIX_MAX_CONCURRENT"):
        OrchestrationPolicy.from_env()


def test_process_finding_staged_records_classify(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "auth.py"
    source.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    engine = AutoFixEngine(project_id=1, enable_ai_reasoner=False)
    finding = _finding(str(source))
    result, stages = engine._process_finding_staged(finding, 0)
    assert result.pattern_id == "hardcoded_secret"
    names = [s.stage_name for s in stages]
    assert "classify" in names
    assert any(s.stage_name == "watchdog" for s in stages)
    assert all(isinstance(s.status, StageStatus) for s in stages)


def test_budget_manager_pr_rate_zero_blocks_pr_creation() -> None:
    policy = OrchestrationPolicy(
        max_concurrent_findings=1,
        max_prs_per_minute=0,
        max_llm_cost_usd=0.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    budget = BudgetManager(policy)
    bd = budget.check_pr_budget_sync()
    assert bd.allowed is False
    assert bd.budget_type == "pr_per_minute"


def test_orchestrator_run_sync_merges_orchestration_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTOFIX_DRY_RUN", "1")
    source = tmp_path / "auth.py"
    source.write_text('SECRET_KEY = "hardcoded"\n', encoding="utf-8")
    engine = AutoFixEngine(project_id=2, enable_ai_reasoner=False)
    policy = OrchestrationPolicy(
        max_concurrent_findings=2,
        max_prs_per_minute=10,
        max_llm_cost_usd=0.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    orch = AutoFixOrchestrator(engine, policy=policy)
    payload = {"findings": [_finding(str(source))]}
    report = orch.run_sync(payload)
    row = report["autofix_results"][0]
    assert "metadata" in row
    assert "orchestration" in row["metadata"]
    assert row["metadata"]["orchestration"]["evidence"]["unavailable_reason"] == "context_graph_not_configured"
    assert any(s["stage_name"] == "classify" for s in row["metadata"]["orchestration"]["stages"])


def test_orchestrator_llm_budget_blocks_before_engine(tmp_path: Path) -> None:
    policy = OrchestrationPolicy(
        max_concurrent_findings=1,
        max_prs_per_minute=10,
        max_llm_cost_usd=1.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    budget = BudgetManager(policy)
    budget.record_llm_cost_sync(5.0)
    engine = MagicMock(spec=AutoFixEngine)
    engine.project_id = 3
    engine._process_finding_staged = MagicMock()
    orch = AutoFixOrchestrator(engine, policy=policy, budget=budget)
    payload = {"findings": [{"id": "x", "locations": []}]}
    report = orch.run_sync(payload)
    engine._process_finding_staged.assert_not_called()
    first = report["autofix_results"][0]
    assert first["metadata"]["orchestration"]["final_status"] == "blocked"


def test_orchestrator_cancellation_before_processing() -> None:
    engine = MagicMock(spec=AutoFixEngine)
    engine.project_id = 4
    token = CancellationToken()
    token.cancel()
    policy = OrchestrationPolicy(
        max_concurrent_findings=2,
        max_prs_per_minute=10,
        max_llm_cost_usd=0.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    orch = AutoFixOrchestrator(engine, policy=policy, cancellation=token)
    payload = {"findings": [{"id": "c1", "locations": []}]}
    report = orch.run_sync(payload)
    engine._process_finding_staged.assert_not_called()
    assert report["autofix_results"][0]["metadata"]["orchestration"]["cancelled"] is True


async def test_evidence_provider_called_once_per_finding() -> None:
    calls: list[str] = []

    class CountingEvidence(EvidenceProvider):
        async def get_evidence(self, finding, source_file):
            calls.append(str(finding.get("id")))
            return EvidenceSummary(partial=True)

    engine = MagicMock(spec=AutoFixEngine)
    engine.project_id = 5
    stub = AutoFixResult(
        finding_id="a",
        pattern_id="p",
        tier=Tier.TIER_1,
        patch="",
        confidence=1.0,
        validation_results=ValidationResults(syntax="pass", static="pass", semantic="pass", safe=True),
        strategy="stub",
        metadata={},
        tier_reason=(),
    )
    engine._process_finding_staged = MagicMock(return_value=(stub, []))

    policy = OrchestrationPolicy(
        max_concurrent_findings=2,
        max_prs_per_minute=10,
        max_llm_cost_usd=0.0,
        enable_context_evidence=False,
        enable_watchdog=False,
        fail_fast=False,
    )
    ev = CountingEvidence()
    orch = AutoFixOrchestrator(engine, policy=policy, evidence=ev)
    await orch.run_findings([{"id": "a"}, {"id": "b"}])
    assert calls == ["a", "b"]


def test_orchestrated_result_to_dict_nested() -> None:
    inner = AutoFixResult(
        finding_id="f",
        pattern_id="p",
        tier=Tier.TIER_1,
        patch="x",
        confidence=1.0,
        validation_results=ValidationResults(syntax="pass", static="pass", semantic="pass", safe=True),
        strategy="ok",
        metadata={},
        tier_reason=(),
    )
    o = OrchestratedResult(
        finding_id="f",
        autofix_result=inner,
        stages=[],
        evidence=EvidenceSummary(unavailable_reason="stub"),
    )
    d = o.to_dict()
    assert d["metadata"]["orchestration"]["evidence"]["unavailable_reason"] == "stub"
