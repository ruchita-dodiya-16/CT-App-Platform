"""AutoFix policy package — YAML-driven confidence scoring and tier assignment.

Public API
----------
``policy.contracts``   — typed input/output models (EvidenceSummary, ValidationSummary, …)
``policy.reasons``     — stable reason string constants
``policy.loader``      — YAML policy loader (load_confidence_policy, load_tiering_policy)
``policy.evaluator``   — v2 evaluators (score_confidence_v2, assign_tier_v2)
``policy.defaults``    — env-var helpers for new policy env vars
"""

from __future__ import annotations

from project_analysis.Auto.policy.contracts import (
    ConfidenceAdjustment,
    ConfidenceDecision,
    EvidenceSummary,
    FixCandidateSummary,
    PolicyEvaluationContext,
    TierDecision,
    ValidationSummary,
)
from project_analysis.Auto.policy.evaluator import assign_tier_v2, score_confidence_v2
from project_analysis.Auto.policy.loader import (
    load_confidence_policy,
    load_tiering_policy,
    validate_confidence_policy,
    validate_tiering_policy,
)

__all__ = [
    # Contracts
    "EvidenceSummary",
    "ValidationSummary",
    "FixCandidateSummary",
    "ConfidenceAdjustment",
    "ConfidenceDecision",
    "TierDecision",
    "PolicyEvaluationContext",
    # Evaluators
    "score_confidence_v2",
    "assign_tier_v2",
    # Loader
    "load_confidence_policy",
    "load_tiering_policy",
    "validate_confidence_policy",
    "validate_tiering_policy",
]
