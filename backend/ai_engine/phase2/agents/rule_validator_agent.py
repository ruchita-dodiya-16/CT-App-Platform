"""
Rule validation — composes Phase 1's ``ValidationAgent`` with the
``rules_engine.accessor`` and diff normalization.

Loads rules via accessor, optionally filters by affected files from
the diff, runs the LLM validation agent, and returns structured output.
"""

from __future__ import annotations

import logging

from policy_intelligence.rule_selector import select_relevant_rules
from policy_intelligence.rules_schema import (
    IntentOutput,
    ValidationOutput,
    ValidationSuggestion,
)
from policy_intelligence.validation_output_builder import build_validation_output

from phase2.hooks.diff_normalizer import NormalizedDiff
from phase2.utils.rule_matcher import filter_rules_by_files

logger = logging.getLogger(__name__)


def validate_against_rules(
    diff: NormalizedDiff,
    org_id: str,
    project_id: str,
    *,
    intent_hint: str = "",
    cwd: str | None = None,
    model: str | None = None,
) -> tuple[ValidationOutput, list[str]]:
    """Validate a normalized diff against org + project rules.

    Returns ``(ValidationOutput, errors)`` where errors captures rule
    loading or agent failures without raising.
    """
    errors: list[str] = []

    try:
        from rules_engine.accessor import get_combined_rules

        rules_response = get_combined_rules(org_id, project_id)
        errors.extend(rules_response.errors)
        all_rules = rules_response.rules
    except Exception as exc:
        logger.warning("Failed to load rules via accessor: %s", exc)
        errors.append(f"Rule loading failed: {exc}")
        return ValidationOutput(
            follows_rules=True,
            violations=[],
            suggestions=[
                ValidationSuggestion(
                    text="Could not load rules for validation",
                    related_rule_ids=[],
                )
            ],
        ), errors

    file_paths = diff.file_paths
    if file_paths:
        filtered = filter_rules_by_files(all_rules, file_paths)
    else:
        filtered = all_rules

    intent = IntentOutput(
        intent=intent_hint or "code change",
        entities=[],
        risk_areas=[],
    )
    selected = select_relevant_rules(
        intent,
        filtered,
        [],
        max_rules=40,
        min_score=0.0,
    )

    if not selected:
        return ValidationOutput(
            follows_rules=True,
            violations=[],
            suggestions=[],
        ), errors

    ctx = [r.to_dict() for r in selected]
    code_text = diff.raw_text or ""

    try:
        from policy_intelligence.validation_agent import run_validation_agent

        raw = run_validation_agent(
            rules_context=ctx,
            code_or_diff=code_text,
            cwd=cwd,
            model=model,
        )
        result = build_validation_output(raw)
        return result, errors

    except Exception as exc:
        logger.warning("Validation agent failed: %s", exc)
        errors.append(f"Validation agent failed: {exc}")
        return ValidationOutput(
            follows_rules=True,
            violations=[],
            suggestions=[
                ValidationSuggestion(
                    text="Validation agent unavailable; manual review recommended",
                    related_rule_ids=[],
                )
            ],
        ), errors
