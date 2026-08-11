"""LLM layer for AutoFix — gateway, multi-candidate generation, repair loop.

Public surface:
- contracts: typed data models
- config: LLMConfig loaded from env vars
- gateway: LLMGateway protocol + LiteLLMGateway
- fake_gateway: FakeLLMGateway for deterministic tests
- repair_loop: run_llm_fix_pipeline entry point
- evidence: EvidenceSummary stub factory
- safety: LLM output guardrails
- budget: BudgetTracker token/cost enforcement
"""

from project_analysis.Auto.llm.contracts import (
    EvidenceSummary,
    LLMDecision,
    LLMFixCandidate,
    LLMFixRequest,
    LLMRepairRequest,
    LLMResponse,
    LLMUsage,
)
from project_analysis.Auto.llm.repair_loop import run_llm_fix_pipeline

__all__ = [
    "EvidenceSummary",
    "LLMDecision",
    "LLMFixCandidate",
    "LLMFixRequest",
    "LLMRepairRequest",
    "LLMResponse",
    "LLMUsage",
    "run_llm_fix_pipeline",
]
