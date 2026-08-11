"""
Schema Validator — Task B2.

Validates YAML rule documents against the shared contract without raising
exceptions. Returns structured ``ValidationResult`` objects with per-rule,
per-field error details so callers can decide how to handle issues.

Delegates normalization to ``policy_intelligence.rules_schema`` but adds
granular field-level checks and structured error reporting.
"""

from __future__ import annotations

import logging
from typing import Any

from policy_intelligence.rules_schema import (
    REQUIRED_RULE_KEYS,
    RuleRecord,
    rule_dict_to_record,
)

from rules_engine.schemas import VALID_SEVERITIES, ValidationError, ValidationResult

logger = logging.getLogger(__name__)


def validate_rules_document(data: Any) -> ValidationResult:
    """Validate a full rules YAML document (root ``{"rules": [...]}``)."""
    errors: list[ValidationError] = []
    valid_records: list[RuleRecord] = []

    if not isinstance(data, dict):
        errors.append(
            ValidationError(
                index=-1,
                rule_id=None,
                field="root",
                message="YAML root must be a mapping with key 'rules'",
            )
        )
        return ValidationResult(valid=False, rules=[], errors=errors)

    rules_list = data.get("rules")
    if rules_list is None:
        errors.append(
            ValidationError(
                index=-1,
                rule_id=None,
                field="rules",
                message="Missing required top-level key 'rules'",
            )
        )
        return ValidationResult(valid=False, rules=[], errors=errors)

    if not isinstance(rules_list, list):
        errors.append(
            ValidationError(
                index=-1,
                rule_id=None,
                field="rules",
                message=f"'rules' must be a list, got {type(rules_list).__name__}",
            )
        )
        return ValidationResult(valid=False, rules=[], errors=errors)

    for i, item in enumerate(rules_list):
        rule_errors = _validate_single_rule(i, item)
        if rule_errors:
            errors.extend(rule_errors)
        else:
            try:
                record = rule_dict_to_record(item)
                valid_records.append(record)
            except Exception as exc:
                errors.append(
                    ValidationError(
                        index=i,
                        rule_id=_get_rule_id(item),
                        field="*",
                        message=f"Normalization failed: {exc}",
                    )
                )

    return ValidationResult(
        valid=len(errors) == 0,
        rules=valid_records,
        errors=errors,
    )


def validate_rule(rule_dict: dict[str, Any], *, index: int = 0) -> ValidationResult:
    """Validate a single rule dict. Convenience wrapper for one-off checks."""
    if not isinstance(rule_dict, dict):
        err = ValidationError(
            index=index,
            rule_id=None,
            field="*",
            message=f"Rule must be a mapping, got {type(rule_dict).__name__}",
        )
        return ValidationResult(valid=False, rules=[], errors=[err])

    errors = _validate_single_rule(index, rule_dict)
    if errors:
        return ValidationResult(valid=False, rules=[], errors=errors)

    try:
        record = rule_dict_to_record(rule_dict)
        return ValidationResult(valid=True, rules=[record], errors=[])
    except Exception as exc:
        err = ValidationError(
            index=index,
            rule_id=_get_rule_id(rule_dict),
            field="*",
            message=f"Normalization failed: {exc}",
        )
        return ValidationResult(valid=False, rules=[], errors=[err])


def _validate_single_rule(index: int, item: Any) -> list[ValidationError]:
    """Return a list of field-level errors for one rule entry (empty = valid)."""
    errors: list[ValidationError] = []
    rule_id = None

    if not isinstance(item, dict):
        errors.append(
            ValidationError(
                index=index,
                rule_id=None,
                field="*",
                message=f"rules[{index}] must be a mapping, got {type(item).__name__}",
            )
        )
        return errors

    rule_id = _get_rule_id(item)

    missing = REQUIRED_RULE_KEYS - item.keys()
    for key in sorted(missing):
        errors.append(
            ValidationError(
                index=index,
                rule_id=rule_id,
                field=key,
                message=f"Missing required field '{key}'",
            )
        )

    if "severity" in item:
        sev = str(item["severity"]).strip().lower()
        if sev not in VALID_SEVERITIES:
            errors.append(
                ValidationError(
                    index=index,
                    rule_id=rule_id,
                    field="severity",
                    message=(
                        f"Invalid severity '{item['severity']}'; must be one of: {', '.join(sorted(VALID_SEVERITIES))}"
                    ),
                )
            )

    for list_field in ("applies_to", "patterns", "anti_patterns", "guidance"):
        if list_field in item and not isinstance(item[list_field], list):
            errors.append(
                ValidationError(
                    index=index,
                    rule_id=rule_id,
                    field=list_field,
                    message=f"'{list_field}' must be a list, got {type(item[list_field]).__name__}",
                )
            )

    for str_field in ("id", "title", "description"):
        if str_field in item and not isinstance(item[str_field], str):
            errors.append(
                ValidationError(
                    index=index,
                    rule_id=rule_id,
                    field=str_field,
                    message=f"'{str_field}' must be a string, got {type(item[str_field]).__name__}",
                )
            )

    if "title" in item and isinstance(item["title"], str) and not item["title"].strip():
        errors.append(
            ValidationError(
                index=index,
                rule_id=rule_id,
                field="title",
                message="'title' must not be empty",
            )
        )

    return errors


def _get_rule_id(item: Any) -> str | None:
    """Extract rule id from a dict-like item, or None."""
    if isinstance(item, dict):
        val = item.get("id")
        return str(val) if val is not None else None
    return None
