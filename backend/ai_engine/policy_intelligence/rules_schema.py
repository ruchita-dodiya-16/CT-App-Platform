"""
Frozen schemas for org/project rules YAML and shared JSON payloads (Phase 0).

Used by yaml_store validation and services. Agents emit dicts that are normalized
into ``RuleRecord``.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Severity = Literal["low", "medium", "high", "critical"]

REQUIRED_RULE_KEYS = frozenset(
    {
        "id",
        "title",
        "description",
        "severity",
        "applies_to",
        "patterns",
        "anti_patterns",
        "guidance",
    }
)


@dataclass
class RuleRecord:
    """One row in org_rules.yaml / project_rules.yaml."""

    id: str
    title: str
    description: str
    severity: str
    applies_to: list[str]
    patterns: list[str]
    anti_patterns: list[str]
    guidance: list[str]
    tags: list[str] = field(default_factory=list)
    source_refs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class IntentOutput:
    """Milestone 2.2 / Task A4 output."""

    intent: str
    entities: list[str] = field(default_factory=list)
    risk_areas: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class GuidancePayload:
    """Pre-generation guidance for coding agents / hooks."""

    intent: str
    relevant_rules: list[dict[str, Any]]
    guidance: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationViolation:
    rule_id: str
    detail: str
    severity: str = "medium"


@dataclass
class ValidationSuggestion:
    text: str
    related_rule_ids: list[str] = field(default_factory=list)


@dataclass
class ValidationOutput:
    """Post-generation validation contract (Agent B consumer)."""

    follows_rules: bool
    violations: list[ValidationViolation]
    suggestions: list[ValidationSuggestion]

    def to_dict(self) -> dict[str, Any]:
        return {
            "follows_rules": self.follows_rules,
            "violations": [asdict(v) for v in self.violations],
            "suggestions": [asdict(s) for s in self.suggestions],
        }


def _as_str_list(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [str(v).strip()] if str(v).strip() else []


def _normalize_rule_dict(raw: dict[str, Any]) -> dict[str, Any]:
    rid = str(raw.get("id", "")).strip() or _slug_id(str(raw.get("title", "rule")))
    return {
        "id": rid,
        "title": str(raw.get("title", "")).strip(),
        "description": str(raw.get("description", "")).strip(),
        "severity": str(raw.get("severity", "medium")).strip().lower(),
        "applies_to": _as_str_list(raw.get("applies_to")),
        "patterns": _as_str_list(raw.get("patterns")),
        "anti_patterns": _as_str_list(raw.get("anti_patterns")),
        "guidance": _as_str_list(raw.get("guidance")),
        "tags": _as_str_list(raw.get("tags")),
        "source_refs": _as_str_list(raw.get("source_refs")),
    }


def _slug_id(title: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "_", title.lower()).strip("_")
    return (s[:48] or "rule") + "_auto"


def rule_dict_to_record(d: dict[str, Any]) -> RuleRecord:
    n = _normalize_rule_dict(d)
    return RuleRecord(
        id=n["id"],
        title=n["title"],
        description=n["description"],
        severity=n["severity"],
        applies_to=n["applies_to"],
        patterns=n["patterns"],
        anti_patterns=n["anti_patterns"],
        guidance=n["guidance"],
        tags=n["tags"],
        source_refs=n["source_refs"],
    )


def validate_rule_dict(d: dict[str, Any]) -> RuleRecord:
    """Validate one rule object; raises ValueError on missing required semantics."""
    r = rule_dict_to_record(d)
    if not r.title:
        raise ValueError("rule.title is required")
    if r.severity not in ("low", "medium", "high", "critical"):
        r = RuleRecord(**{**asdict(r), "severity": "medium"})
    return r


def validate_rules_document(data: Any) -> list[RuleRecord]:
    """
    Validate YAML root ``{"rules": [ ... ]}`` and return normalized records.
    """
    if not isinstance(data, dict):
        raise ValueError("YAML root must be a mapping with key 'rules'")
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError("'rules' must be a list")
    out: list[RuleRecord] = []
    for i, item in enumerate(rules):
        if not isinstance(item, dict):
            raise ValueError(f"rules[{i}] must be an object")
        missing = REQUIRED_RULE_KEYS - item.keys()
        if missing:
            for k in sorted(missing):
                if k in ("patterns", "anti_patterns", "guidance", "applies_to"):
                    item.setdefault(k, [])
                elif k == "description":
                    item.setdefault(k, "")
                elif k == "title":
                    item.setdefault(k, "")
                elif k == "severity":
                    item.setdefault(k, "medium")
                elif k == "id":
                    item.setdefault(k, "")
        out.append(validate_rule_dict(item))
    return out


def rules_records_to_yaml_dict(records: list[RuleRecord]) -> dict[str, Any]:
    return {"rules": [r.to_dict() for r in records]}
