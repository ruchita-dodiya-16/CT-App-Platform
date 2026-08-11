from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class FixType(str, Enum):
    DETERMINISTIC = "DETERMINISTIC"
    HYBRID = "HYBRID"
    AI_ONLY = "AI_ONLY"


class Tier(str, Enum):
    TIER_1 = "TIER_1"
    TIER_2 = "TIER_2"
    TIER_3 = "TIER_3"


class PatchMethod(str, Enum):
    """How the patch was generated within its source category.

    AST              – pure AST-based rewrite (tree-sitter, libCST, ast module).
    AST_PLUS_REGEX   – AST used for structural analysis; regex/text for final edit.
    REGEX_FALLBACK   – deterministic regex/text after AST failed or unavailable.
    BOUNDED_LLM      – small, localized LLM adjustment anchored by a deterministic
                       pattern; single file, bounded scope.
    HYBRID_LLM       – LLM drove the main patch with deterministic context.
    ADVISORY         – no patch produced; advisory / Tier-3 only.
    """

    AST = "ast"
    AST_PLUS_REGEX = "ast_plus_regex"
    REGEX_FALLBACK = "regex_fallback"
    BOUNDED_LLM = "bounded_llm"
    HYBRID_LLM = "hybrid_llm"
    ADVISORY = "advisory"


class PatchSource(str, Enum):
    """Provenance of a generated patch.

    DETERMINISTIC                – produced entirely by a deterministic codemod
                                   (AST or regex).
    DETERMINISTIC_AST            – pure AST-based deterministic patch.
    DETERMINISTIC_REGEX          – pure regex-based deterministic patch.
    DETERMINISTIC_AST_REGEX_HYBRID – AST used to locate the target region;
                                   regex/text edit applied within that region.
                                   Still fully deterministic (no LLM).
    BOUNDED_LLM                 – deterministic pattern matched; LLM made a
                                   localized, bounded adjustment within the same
                                   file/region.
    HYBRID_LLM                  – deterministic context used but LLM drove the
                                   main patch (multi-file, larger diff, or lower
                                   deterministic confidence).
    ADVISORY                    – no patch produced; Tier-3 advisory only.
    """

    DETERMINISTIC = "deterministic"
    DETERMINISTIC_AST = "deterministic_ast"
    DETERMINISTIC_REGEX = "deterministic_regex"
    DETERMINISTIC_AST_REGEX_HYBRID = "deterministic_ast_regex_hybrid"
    BOUNDED_LLM = "bounded_llm"
    HYBRID_LLM = "hybrid_llm"
    ADVISORY = "advisory"


@dataclass(frozen=True)
class ValidationRules:
    syntax: bool = True
    static: bool = True
    semantic: bool = True


@dataclass(frozen=True)
class MatchConditions:
    title_keywords: tuple[str, ...]
    archetypes: tuple[str, ...]
    categories: tuple[str, ...] = ()


@dataclass(frozen=True)
class PatternFixability:
    """Registry metadata for UX: deterministic coverage, AI refinement, safe auto-apply."""

    deterministic_possible: bool = True
    requires_ai_refinement: bool = False
    safe_auto_apply: bool = True


@dataclass(frozen=True)
class FixPattern:
    id: str
    match_conditions: MatchConditions
    fix_type: FixType
    language: str
    codemod_function: Callable[..., Any] | None
    validation_rules: ValidationRules
    confidence_base: float
    fixability: PatternFixability = PatternFixability()


@dataclass(frozen=True)
class ValidationResults:
    syntax: str
    static: str
    semantic: str
    safe: bool
    # V2: not_run = legacy / skipped; pass/fail = executed
    exploit_replay: str = "not_run"
    invariants: str = "not_run"
    diff_consistency: str = "pass"
    intent_bounds: str = "not_run"
    # D2-T2: structured probe results and sandbox diagnostics (backward-compatible defaults)
    exploit_probe_results: tuple[dict[str, Any], ...] = ()
    sandbox_metadata: dict[str, Any] = field(default_factory=dict)
    validator_warnings: tuple[str, ...] = ()

    @property
    def syntax_is_tool_unavailable(self) -> bool:
        """True when syntax validation could not run because the tool is missing."""
        return self.syntax == "tool_unavailable"

    @property
    def passed(self) -> bool:
        if self.diff_consistency != "pass":
            return False
        if self.intent_bounds == "fail":
            return False
        # "tool_unavailable" is a soft pass — lets the patch reach tiering where
        # the evaluator caps at Tier 2 with reason "validation_tool_unavailable".
        syntax_ok = self.syntax in ("pass", "tool_unavailable")
        if not (syntax_ok and self.static == "pass" and self.semantic == "pass" and self.safe):
            return False
        # NOT_BLOCKED is hard fail; UNKNOWN allowed for overall validation.passed (tier capped separately)
        if self.exploit_replay == "fail":
            return False
        if self.exploit_replay not in ("not_run", "pass", "unknown"):
            return False
        if self.invariants not in ("not_run", "pass"):
            return False
        return True


def skipped_validation_results() -> ValidationResults:
    """Placeholder when strict validation was not run (e.g. repair-loop escalation)."""
    return ValidationResults(
        syntax="fail",
        static="fail",
        semantic="fail",
        safe=False,
        exploit_replay="not_run",
        invariants="not_run",
        diff_consistency="pass",
        intent_bounds="pass",
    )


@dataclass(frozen=True)
class AutoFixResult:
    finding_id: str
    pattern_id: str
    tier: Tier
    patch: str
    confidence: float
    validation_results: ValidationResults
    strategy: str
    metadata: dict[str, Any] = field(default_factory=dict)
    exploit_context: dict[str, Any] | None = None
    fix_intent: dict[str, Any] | None = None
    exploit_validation: dict[str, Any] | None = None
    tier_reason: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        vr = self.validation_results or skipped_validation_results()
        out: dict[str, Any] = {
            "finding_id": self.finding_id,
            "pattern_id": self.pattern_id,
            "tier": self.tier.value,
            "patch": self.patch,
            "confidence": self.confidence,
            "tier_reason": list(self.tier_reason),
            "validation_results": {
                "syntax": vr.syntax,
                "static": vr.static,
                "semantic": vr.semantic,
                "safe": vr.safe,
                "exploit_replay": vr.exploit_replay,
                "invariants": vr.invariants,
                "diff_consistency": vr.diff_consistency,
                "intent_bounds": vr.intent_bounds,
                "exploit_probe_results": list(vr.exploit_probe_results),
                "sandbox_metadata": dict(vr.sandbox_metadata),
                "validator_warnings": list(vr.validator_warnings),
            },
            "strategy": self.strategy,
            "metadata": self.metadata,
        }
        if self.exploit_context is not None:
            out["exploit_context"] = self.exploit_context
        if self.fix_intent is not None:
            out["fix_intent"] = self.fix_intent
        if self.exploit_validation is not None:
            out["exploit_validation"] = self.exploit_validation
        return out


@dataclass
class PatchAttemptResult:
    """Result of a single patch generation attempt within the pipeline."""

    method: PatchMethod = PatchMethod.ADVISORY
    success: bool = False
    diff: str = ""
    original_code: str = ""
    modified_code: str = ""
    changed_lines: int = 0
    changed_files: int = 0
    failure_reason: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "method": self.method.value if hasattr(self.method, "value") else str(self.method),
            "success": self.success,
            "changed_lines": self.changed_lines,
            "changed_files": self.changed_files,
            "failure_reason": self.failure_reason,
            "metadata": self.metadata,
        }


@dataclass
class PatchGenerationTrace:
    """Aggregated trace of the full patch generation pipeline run."""

    finding_id: str = ""
    pattern_id: str = ""
    language: str = ""
    selected: "PatchAttemptResult | None" = None
    attempts: tuple["PatchAttemptResult", ...] = ()
    final_method: PatchMethod = PatchMethod.ADVISORY
    has_patch: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "pattern_id": self.pattern_id,
            "language": self.language,
            "final_method": self.final_method.value if hasattr(self.final_method, "value") else str(self.final_method),
            "has_patch": self.has_patch,
            "attempts": [a.to_dict() for a in self.attempts],
        }
