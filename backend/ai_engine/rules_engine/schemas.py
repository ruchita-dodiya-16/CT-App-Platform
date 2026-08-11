"""
Data structures for the rules engine access layer.

Reuses ``RuleRecord`` and ``Severity`` from ``policy_intelligence.rules_schema``
and adds wrapper types for structured API responses and validation results.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

from policy_intelligence.rules_schema import (
    RuleRecord,
)

RuleSource = Literal["org", "project"]

VALID_SEVERITIES: frozenset[str] = frozenset({"low", "medium", "high", "critical"})


@dataclass
class SourcedRule:
    """A rule enriched with its origin (org or project level)."""

    rule: RuleRecord
    source: RuleSource
    org_id: str
    project_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule.to_dict(),
            "source": self.source,
            "org_id": self.org_id,
            "project_id": self.project_id,
        }


@dataclass
class RulesResponse:
    """Structured response from rule access APIs."""

    rules: list[RuleRecord]
    sourced_rules: list[SourcedRule]
    org_id: str
    project_id: str | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.rules)

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rules": [r.to_dict() for r in self.rules],
            "sourced_rules": [sr.to_dict() for sr in self.sourced_rules],
            "org_id": self.org_id,
            "project_id": self.project_id,
            "count": self.count,
            "errors": self.errors,
        }


@dataclass
class ValidationError:
    """One validation issue for a specific rule entry."""

    index: int
    rule_id: str | None
    field: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationResult:
    """Result of schema validation on a rules document or list of rule dicts."""

    valid: bool
    rules: list[RuleRecord]
    errors: list[ValidationError]

    @property
    def error_count(self) -> int:
        return len(self.errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "rules": [r.to_dict() for r in self.rules],
            "errors": [e.to_dict() for e in self.errors],
            "error_count": self.error_count,
        }
