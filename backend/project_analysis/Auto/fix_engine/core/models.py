from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class TierHint(str, Enum):
    TIER_1 = "TIER_1"
    TIER_2 = "TIER_2"
    TIER_3 = "TIER_3"


@dataclass(frozen=True)
class FindingLocation:
    file: str
    lines: str


@dataclass(frozen=True)
class SecurityFinding:
    title: str
    archetype: str
    severity: str
    locations: list[FindingLocation]
    evidence: str
    fix: str

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "SecurityFinding":
        locations = [FindingLocation(file=item["file"], lines=item["lines"]) for item in payload.get("locations", [])]
        return cls(
            title=payload["title"],
            archetype=payload["archetype"],
            severity=payload["severity"],
            locations=locations,
            evidence=payload.get("evidence", ""),
            fix=payload.get("fix", ""),
        )


@dataclass(frozen=True)
class TextEdit:
    start: int
    end: int
    replacement: str


@dataclass(frozen=True)
class ValidationRules:
    syntax_valid: bool = True
    no_missing_imports: bool = True
    no_reference_errors: bool = True


@dataclass(frozen=True)
class FixPatternMetadata:
    id: str
    supported_languages: tuple[str, ...]
    confidence_score: float
    tier_hint: TierHint
    title_keywords: tuple[str, ...]
    archetypes: tuple[str, ...]
    evidence_regexes: tuple[str, ...] = ()
    validation_rules: ValidationRules = field(default_factory=ValidationRules)


@dataclass(frozen=True)
class PatternMatch:
    pattern_id: str
    language: str
    confidence: float
    score: float
    tier: TierHint


@dataclass(frozen=True)
class ValidationResult:
    syntax: str
    imports: str
    semantics: str
    details: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.syntax == "pass" and self.imports == "pass" and self.semantics == "pass"


@dataclass(frozen=True)
class FixExecutionResult:
    pattern_id: str
    language: str
    patch: str
    confidence: float
    validation: ValidationResult
    tier: TierHint

    def to_dict(self) -> dict[str, Any]:
        return {
            "pattern_id": self.pattern_id,
            "language": self.language,
            "patch": self.patch,
            "confidence": self.confidence,
            "validation": {
                "syntax": self.validation.syntax,
                "imports": self.validation.imports,
                "semantics": self.validation.semantics,
            },
            "tier": self.tier.value,
        }
