"""
Structured response for pre-generation guidance.

Wraps Phase 1's ``GuidancePayload`` with metadata (timing, rule counts,
loading errors) that IDE consumers need.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GuidanceResponse:
    """Full response from the pre-generation orchestrator."""

    intent: str
    relevant_rules: list[dict[str, Any]]
    guidance: list[str]
    rule_count: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def has_guidance(self) -> bool:
        return bool(self.guidance)

    @property
    def has_errors(self) -> bool:
        return bool(self.errors)

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "relevant_rules": self.relevant_rules,
            "guidance": self.guidance,
            "rule_count": self.rule_count,
            "errors": self.errors,
            "has_guidance": self.has_guidance,
        }
