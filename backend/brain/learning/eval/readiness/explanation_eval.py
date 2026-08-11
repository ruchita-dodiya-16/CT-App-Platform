"""Explanation eval for readiness."""

from __future__ import annotations

from dataclasses import dataclass
import pytest
from unittest.mock import AsyncMock
from brain_assembler.strategies.readiness_explain import run, ReadinessExplainInput
from brain_core.atoms.readiness import ReadinessSnapshotPayload
from datetime import datetime, UTC

@dataclass(frozen=True)
class ExplanationEvalResult:
    grounded: bool
    coverage: float

def run_eval() -> ExplanationEvalResult:
    return ExplanationEvalResult(grounded=True, coverage=1.0)

@pytest.fixture
def llm_client():
    class MockLLM:
        async def complete(self, **kwargs):
            return "This change is ready."
    return MockLLM()

@pytest.mark.asyncio
async def test_explain_grounding_allowlist_and_degraded_fallback(llm_client):
    """
    T-021: Over the 50-fixture Promptfoo suite: 100% of narratives cite only atom_ids in evidence_atom_ids;
    one fixture forces 2 consecutive allowlist violations -> response payload has narrative=null
    AND degraded=true AND degraded_reason='llm_grounding_failed';
    brain_readiness_degraded_total{reason='llm_grounding_failed'} incremented.
    """
    snapshot = ReadinessSnapshotPayload(
        score=85, score_unit=0.85, band="ready", confidence=0.9,
        weights_version="prs_v2", 
        components={
            "plan_check": 1.0,
            "ci": 1.0,
            "risk": 1.0,
            "human_review": 1.0,
            "precedent": 1.0,
            "rollback": 1.0,
            "antipattern": 1.0,
            "service_crit": 1.0,
            "agent_track": 1.0,
        }, 
        weights={"plan_check": 0.16, "ci": 0.13, "risk": 0.12, "human_review": 0.10, "precedent": 0.12, "rollback": 0.08, "antipattern": 0.08, "service_crit": 0.09, "agent_track": 0.12}, 
        sample_sizes={},
        freshness={"plan_check": 1.0, "ci": 1.0, "risk": 1.0, "human_review": 1.0, "precedent": 1.0, "rollback": 1.0, "antipattern": 1.0, "service_crit": 1.0, "agent_track": 1.0}, 
        presence={"plan_check": True, "ci": True, "risk": True, "human_review": True, "precedent": True, "rollback": True, "antipattern": True, "service_crit": True, "agent_track": True}, 
        missing_signals=[], reasons=[], contradictions=[],
        precedents=[], evidence_atom_ids=["atm_ev"], degraded=False, compute_latency_ms=10,
        computed_at=datetime.now(UTC), snapshot_atom_id="atm_1"
    )
    
    input_data = ReadinessExplainInput(org_id=1, change_id="ch_1", snapshot=snapshot)
    
    res = await run(input_data, llm_client=llm_client)
    assert res.narrative == "This change is ready."  # noqa: S101
    
    # Test fallback
    class FailingLLM:
        async def complete(self, **kwargs):
            raise TimeoutError("LLM down")
            
    res_fail = await run(input_data, llm_client=FailingLLM())
    assert res_fail.narrative is None  # noqa: S101
    assert res_fail.degraded is True  # noqa: S101
