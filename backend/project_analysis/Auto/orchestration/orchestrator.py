"""Async orchestrator wrapping AutoFixEngine with concurrency and cancellation."""

from __future__ import annotations

import asyncio
from typing import Any

from project_analysis.Auto.engine import AutoFixEngine
from project_analysis.Auto.models import AutoFixResult, Tier, ValidationResults
from project_analysis.Auto.orchestration.budget import BudgetManager
from project_analysis.Auto.orchestration.cancellation import CancellationToken, CancelledError
from project_analysis.Auto.orchestration.config import OrchestrationPolicy
from project_analysis.Auto.orchestration.evidence import EvidenceProvider
from project_analysis.Auto.orchestration.models import (
    BudgetDecision,
    OrchestratedResult,
    PolicyDecision,
    StageResult,
    StageStatus,
)


def _placeholder_cancelled_result(finding_id: str, index: int) -> AutoFixResult:
    return AutoFixResult(
        finding_id=finding_id or f"finding_{index + 1}",
        pattern_id="",
        tier=Tier.TIER_3,
        patch="",
        confidence=0.0,
        validation_results=ValidationResults(
            syntax="fail",
            static="fail",
            semantic="fail",
            safe=False,
        ),
        strategy="orchestration_cancelled",
        metadata={"orchestration_cancelled": True},
        tier_reason=("cancelled",),
    )


class AutoFixOrchestrator:
    """Runs AutoFix per-finding with optional concurrency, cancellation, and metadata."""

    def __init__(
        self,
        engine: AutoFixEngine,
        *,
        policy: OrchestrationPolicy | None = None,
        cancellation: CancellationToken | None = None,
        evidence: EvidenceProvider | None = None,
        budget: BudgetManager | None = None,
    ) -> None:
        self.engine = engine
        self.policy = policy or OrchestrationPolicy.from_env()
        self.cancellation = cancellation or CancellationToken()
        self.evidence = evidence or EvidenceProvider()
        self.budget = budget if budget is not None else BudgetManager(self.policy)

    async def run_findings(self, findings: list[dict[str, Any]]) -> list[OrchestratedResult]:
        sem = asyncio.Semaphore(self.policy.max_concurrent_findings)

        async def _one(index: int, finding: dict[str, Any]) -> OrchestratedResult:
            async with sem:
                finding_id = str(finding.get("id") or f"finding_{index + 1}")
                if self.cancellation.cancelled:
                    return OrchestratedResult(
                        finding_id=finding_id,
                        autofix_result=_placeholder_cancelled_result(finding_id, index),
                        stages=[
                            StageResult(
                                stage_name="classify",
                                status=StageStatus.CANCELLED,
                                metadata={"reason": "cancelled_before_start"},
                            )
                        ],
                        cancelled=True,
                        final_status="cancelled",
                        policy_decisions=[],
                        budget_decisions=[],
                    )
                self.cancellation.check_cancelled()
                source_path = None
                try:
                    from pathlib import Path

                    locs = finding.get("locations") or []
                    if locs and isinstance(locs[0], dict):
                        fp = str(locs[0].get("file") or "").strip()
                        if fp:
                            source_path = Path(fp)
                except Exception:
                    source_path = None
                evidence = await self.evidence.get_evidence(finding, source_path)
                llm_bd = self.budget.check_llm_budget_sync()
                budget_rows: list[BudgetDecision] = []
                policy_rows: list[PolicyDecision] = []
                if not llm_bd.allowed:
                    budget_rows.append(llm_bd)
                    policy_rows.append(
                        PolicyDecision(
                            name="llm_budget",
                            allowed=False,
                            reason=llm_bd.reason,
                        )
                    )
                    return OrchestratedResult(
                        finding_id=finding_id,
                        autofix_result=_placeholder_cancelled_result(finding_id, index),
                        stages=[],
                        evidence=evidence,
                        policy_decisions=policy_rows,
                        budget_decisions=budget_rows,
                        cancelled=False,
                        final_status="blocked",
                    )
                budget_rows.append(llm_bd)

                def _run_staged() -> tuple[AutoFixResult, list[StageResult]]:
                    from project_analysis.Auto.orchestration.evidence import to_policy_evidence

                    policy_ev = to_policy_evidence(evidence)
                    return self.engine._process_finding_staged(finding, index, policy_evidence=policy_ev)

                try:
                    result, stages = await asyncio.to_thread(_run_staged)
                except CancelledError:
                    return OrchestratedResult(
                        finding_id=finding_id,
                        autofix_result=_placeholder_cancelled_result(finding_id, index),
                        stages=[],
                        cancelled=True,
                        final_status="cancelled",
                        evidence=evidence,
                        budget_decisions=budget_rows,
                        policy_decisions=policy_rows,
                    )
                return OrchestratedResult(
                    finding_id=result.finding_id,
                    autofix_result=result,
                    stages=stages,
                    evidence=evidence,
                    policy_decisions=policy_rows,
                    budget_decisions=budget_rows,
                    watchdog_window_id=None,
                    watchdog_status="not_configured",
                    cancelled=False,
                    final_status="completed",
                )

        tasks = [_one(i, f) for i, f in enumerate(findings)]
        return list(await asyncio.gather(*tasks))

    def run_findings_sync(self, findings: list[dict[str, Any]]) -> list[OrchestratedResult]:
        return asyncio.run(self.run_findings(findings))

    async def run(self, validated_payload: dict[str, Any]) -> dict[str, Any]:
        findings = validated_payload.get("findings") or []
        rows = await self.run_findings(findings)
        return {
            "project_id": self.engine.project_id,
            "total_findings": len(findings),
            "autofix_results": [r.to_dict() for r in rows],
        }

    def run_sync(self, validated_payload: dict[str, Any]) -> dict[str, Any]:
        return asyncio.run(self.run(validated_payload))
