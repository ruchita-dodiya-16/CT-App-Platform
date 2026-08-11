"""
Structured response for post-generation validation.

Wraps Phase 1's ``ValidationOutput`` with diff metadata, rule counts,
and loading errors for IDE consumers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ValidationResponse:
    """Full response from the post-generation orchestrator."""

    follows_rules: bool
    violations: list[dict[str, Any]]
    suggestions: list[dict[str, Any]]
    files_analyzed: list[str] = field(default_factory=list)
    rule_count: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def violation_count(self) -> int:
        return len(self.violations)

    @property
    def has_violations(self) -> bool:
        return bool(self.violations)

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "follows_rules": self.follows_rules,
            "violations": self.violations,
            "suggestions": self.suggestions,
            "files_analyzed": self.files_analyzed,
            "rule_count": self.rule_count,
            "violation_count": self.violation_count,
            "errors": self.errors,
        }
