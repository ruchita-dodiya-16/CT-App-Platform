"""
Post-generation validation orchestration (Phase 5).
"""

from __future__ import annotations

from policy_intelligence.rule_validation_service import validate_code_against_rules
from policy_intelligence.rules_schema import ValidationOutput


def run_post_generation_validation(
    *,
    code_or_diff: str,
    org_id: str,
    project_id: str,
    intent_hint: str | None = None,
    cwd: str | None = None,
    model: str | None = None,
) -> ValidationOutput:
    """Single entrypoint: diff → validation agent → ValidationOutput."""
    return validate_code_against_rules(
        code_or_diff,
        org_id,
        project_id,
        intent_hint=intent_hint,
        cwd=cwd,
        model=model,
    )
