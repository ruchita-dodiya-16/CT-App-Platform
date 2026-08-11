"""
Policy + Intelligence layer (Agent A).

Implementation lives under ``backend/ai_engine/policy_intelligence/``.
See ``backend/ai_engine/info.md`` for contracts and phase order.
Register SDK agents via
``project_analysis.helpers.create_agents.create_policy_intelligence_agents``.
"""

from policy_intelligence.rules_schema import (
    GuidancePayload,
    IntentOutput,
    RuleRecord,
    ValidationOutput,
    ValidationSuggestion,
    ValidationViolation,
    validate_rules_document,
)
from policy_intelligence.workspace_manager import (
    ensure_org_workspace,
    ensure_project_workspace,
    organisation_workspace_root,
)

__all__ = [
    "GuidancePayload",
    "IntentOutput",
    "RuleRecord",
    "ValidationOutput",
    "ValidationSuggestion",
    "ValidationViolation",
    "validate_rules_document",
    "ensure_org_workspace",
    "ensure_project_workspace",
    "organisation_workspace_root",
]
