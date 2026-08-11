"""
Map validation agent JSON → ValidationOutput (Phase 5).
"""

from __future__ import annotations

from typing import Any

from policy_intelligence.rules_schema import (
    ValidationOutput,
    ValidationSuggestion,
    ValidationViolation,
)


def build_validation_output(data: dict[str, Any]) -> ValidationOutput:
    violations_raw = data.get("violations") or []
    suggestions_raw = data.get("suggestions") or []
    follows = bool(data.get("follows_rules", True))

    violations: list[ValidationViolation] = []
    if isinstance(violations_raw, list):
        for v in violations_raw:
            if not isinstance(v, dict):
                continue
            violations.append(
                ValidationViolation(
                    rule_id=str(v.get("rule_id") or ""),
                    detail=str(v.get("detail") or ""),
                    severity=str(v.get("severity") or "medium"),
                )
            )

    suggestions: list[ValidationSuggestion] = []
    if isinstance(suggestions_raw, list):
        for s in suggestions_raw:
            if isinstance(s, str):
                suggestions.append(ValidationSuggestion(text=s, related_rule_ids=[]))
                continue
            if not isinstance(s, dict):
                continue
            rid = s.get("related_rule_ids") or []
            if not isinstance(rid, list):
                rid = []
            suggestions.append(
                ValidationSuggestion(
                    text=str(s.get("text") or ""),
                    related_rule_ids=[str(x) for x in rid],
                )
            )

    if violations:
        follows = False

    return ValidationOutput(
        follows_rules=follows,
        violations=violations,
        suggestions=suggestions,
    )
