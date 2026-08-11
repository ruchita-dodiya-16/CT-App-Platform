"""
Rule Access Layer — Task B3.

Provides the three public APIs that downstream agents and services consume:

* ``get_org_rules(org_id)`` — org-level rules only
* ``get_project_rules(org_id, project_id)`` — project-level rules only
* ``get_combined_rules(org_id, project_id)`` — merged org + project rules

All functions return ``RulesResponse`` — a consistent structure with the rules
list, source attribution per rule, and any loading/validation errors.
Callers never need to know about YAML file paths or workspace layout.
"""

from __future__ import annotations

import logging

from policy_intelligence.rules_schema import RuleRecord

from rules_engine.loader import (
    load_org_rules,
    load_org_rules_raw,
    load_project_rules,
    load_project_rules_raw,
)
from rules_engine.schemas import RulesResponse, SourcedRule
from rules_engine.validator import validate_rules_document

logger = logging.getLogger(__name__)


def get_org_rules(org_id: str) -> RulesResponse:
    """Load, validate, and return org-level rules.

    Missing files and validation failures are captured in ``errors`` rather than
    raised, so callers always receive a usable ``RulesResponse``.
    """
    errors: list[str] = []
    rules: list[RuleRecord] = []

    raw = load_org_rules_raw(org_id)
    if raw is None:
        errors.append(f"Org rules file not found or unreadable for org_id={org_id}")
    else:
        result = validate_rules_document(raw)
        if not result.valid:
            for ve in result.errors:
                errors.append(
                    f"[rules[{ve.index}].{ve.field}] {ve.message}" + (f" (rule_id={ve.rule_id})" if ve.rule_id else "")
                )
        rules = result.rules

    if not rules and not errors:
        try:
            rules = load_org_rules(org_id)
        except Exception as exc:
            errors.append(f"Unexpected error loading org rules: {exc}")

    sourced = _tag_rules(rules, source="org", org_id=org_id)

    return RulesResponse(
        rules=rules,
        sourced_rules=sourced,
        org_id=org_id,
        errors=errors,
    )


def get_project_rules(org_id: str, project_id: str) -> RulesResponse:
    """Load, validate, and return project-level rules."""
    errors: list[str] = []
    rules: list[RuleRecord] = []

    raw = load_project_rules_raw(org_id, project_id)
    if raw is None:
        errors.append(f"Project rules file not found or unreadable for org_id={org_id}, project_id={project_id}")
    else:
        result = validate_rules_document(raw)
        if not result.valid:
            for ve in result.errors:
                errors.append(
                    f"[rules[{ve.index}].{ve.field}] {ve.message}" + (f" (rule_id={ve.rule_id})" if ve.rule_id else "")
                )
        rules = result.rules

    if not rules and not errors:
        try:
            rules = load_project_rules(org_id, project_id)
        except Exception as exc:
            errors.append(f"Unexpected error loading project rules: {exc}")

    sourced = _tag_rules(rules, source="project", org_id=org_id, project_id=project_id)

    return RulesResponse(
        rules=rules,
        sourced_rules=sourced,
        org_id=org_id,
        project_id=project_id,
        errors=errors,
    )


def get_combined_rules(org_id: str, project_id: str) -> RulesResponse:
    """Load org and project rules, merge them, and return a unified response.

    Merge strategy:
    - All org rules are included first.
    - Project rules are appended.
    - If a project rule has the same ``id`` as an org rule, the project-level
      rule takes precedence (override semantics).
    - Source attribution is preserved on every rule via ``sourced_rules``.

    Errors from either source are collected (non-fatal) so partial results
    are still returned when only one source has issues.
    """
    org_response = get_org_rules(org_id)
    proj_response = get_project_rules(org_id, project_id)

    all_errors: list[str] = []
    all_errors.extend(org_response.errors)
    all_errors.extend(proj_response.errors)

    merged_rules, merged_sourced = _merge_rules(
        org_rules=org_response.rules,
        project_rules=proj_response.rules,
        org_sourced=org_response.sourced_rules,
        project_sourced=proj_response.sourced_rules,
    )

    return RulesResponse(
        rules=merged_rules,
        sourced_rules=merged_sourced,
        org_id=org_id,
        project_id=project_id,
        errors=all_errors,
    )


def _tag_rules(
    rules: list[RuleRecord],
    *,
    source: str,
    org_id: str,
    project_id: str | None = None,
) -> list[SourcedRule]:
    """Wrap each ``RuleRecord`` with source metadata."""
    return [
        SourcedRule(
            rule=r,
            source=source,  # type: ignore[arg-type]
            org_id=org_id,
            project_id=project_id,
        )
        for r in rules
    ]


def _merge_rules(
    *,
    org_rules: list[RuleRecord],
    project_rules: list[RuleRecord],
    org_sourced: list[SourcedRule],
    project_sourced: list[SourcedRule],
) -> tuple[list[RuleRecord], list[SourcedRule]]:
    """Merge org and project rules with project-overrides-org semantics.

    Project rules with the same ``id`` as an org rule replace the org version.
    """
    project_ids: set[str] = {r.id for r in project_rules}

    merged_rules: list[RuleRecord] = []
    merged_sourced: list[SourcedRule] = []

    for rule, sourced in zip(org_rules, org_sourced):
        if rule.id not in project_ids:
            merged_rules.append(rule)
            merged_sourced.append(sourced)

    merged_rules.extend(project_rules)
    merged_sourced.extend(project_sourced)

    return merged_rules, merged_sourced
