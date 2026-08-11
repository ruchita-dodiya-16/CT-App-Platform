"""Typed policy contracts for AutoFix confidence scoring and tier assignment.

All models use frozen dataclasses to match the existing repo style in
models.py and v2_models.py.  No KG / Context Graph imports here.

EvidenceSummary is the canonical definition — llm/contracts.py re-exports it.
When ``evidence.source == "stub"`` (the default), evaluators skip all
evidence-based adjustments to preserve backward compatibility with callers
that have no Context Graph integration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ---------------------------------------------------------------------------
# EvidenceSummary — canonical definition (llm/contracts.py re-exports this)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvidenceSummary:
    """Optional structured evidence injected from a future Context Graph/KG.

    Defaults represent a "stub" state — no real evidence available yet.
    Fields are future-ready only; this class must never import KG modules.

    ``source="stub"`` (the default) signals that no real evidence was injected.
    Evaluators skip evidence-based adjustments when ``is_stub`` is True so that
    callers without a Context Graph observe identical behavior to the pre-v2
    confidence and tiering code.

    This is the future integration seam where Developer 1 / Context Graph will
    later provide real evidence by constructing an EvidenceSummary with
    ``source`` set to something other than "stub".
    """

    has_tests: bool = False
    has_owner: bool = False
    is_hot_path: bool = False
    recent_incidents: bool = False
    dependencies: tuple[str, ...] = ()
    route_hint: str | None = None
    entrypoint_hint: str | None = None
    prior_autofix_attempts: int = 0
    partial: bool = True
    source: str = "stub"
    unhealthy_sources: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_stub(self) -> bool:
        """True when this is a placeholder with no real evidence."""
        return self.source == "stub"

    def to_dict(self) -> dict[str, Any]:
        return {
            "has_tests": self.has_tests,
            "has_owner": self.has_owner,
            "is_hot_path": self.is_hot_path,
            "recent_incidents": self.recent_incidents,
            "dependencies": list(self.dependencies),
            "route_hint": self.route_hint,
            "entrypoint_hint": self.entrypoint_hint,
            "prior_autofix_attempts": self.prior_autofix_attempts,
            "partial": self.partial,
            "source": self.source,
            "unhealthy_sources": list(self.unhealthy_sources),
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# ValidationSummary
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ValidationSummary:
    """Typed summary of validation outcomes for policy evaluation.

    Built from ValidationResults via ``from_validation_results()``.
    Tolerates None and missing fields for safe construction — never crashes.
    """

    syntax_passed: bool = False
    # True when syntax validation tool was unavailable (e.g. tsc not installed).
    # Evaluator uses this to cap at Tier 2 instead of Tier 3.
    syntax_tool_unavailable: bool = False
    static_passed: bool = False
    semantic_passed: bool = False
    patch_safety_passed: bool = False
    # True when exploit_replay is not explicitly "fail" (includes "not_run").
    exploit_replay_passed: bool = True
    # String status from ValidationResults.exploit_replay: "pass"/"fail"/"unknown"/"not_run"
    exploit_replay_status: str | None = None
    # Confidence from ExploitValidation.confidence (None when not available).
    exploit_replay_confidence: float | None = None
    # True when invariants is "pass" or "not_run".
    invariants_passed: bool = True
    diff_consistency_passed: bool = True
    # Equivalent of ValidationResults.passed (all required checks passed).
    all_required_passed: bool = False
    warnings: tuple[str, ...] = ()
    failures: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def from_validation_results(
        validation_results: Any,
        exploit_validation: Any = None,
    ) -> "ValidationSummary":
        """Build ValidationSummary from a ValidationResults object.

        Tolerates None, missing fields, and future D2-T2 probe metadata.
        The optional ``exploit_validation`` argument (an ExploitValidation
        object) is used to extract exploit replay confidence when available.
        Never crashes — returns safe defaults on any error.
        """
        if validation_results is None:
            return ValidationSummary()
        try:
            syntax_raw = getattr(validation_results, "syntax", "fail")
            # "tool_unavailable" is a soft pass at this layer; evaluator caps to Tier 2.
            syntax_passed = syntax_raw in ("pass", "tool_unavailable")
            static_passed = getattr(validation_results, "static", "fail") == "pass"
            semantic_passed = getattr(validation_results, "semantic", "fail") == "pass"
            patch_safety_passed = bool(getattr(validation_results, "safe", False))

            er_status_raw = getattr(validation_results, "exploit_replay", "not_run")
            er_status_str = str(er_status_raw) if er_status_raw is not None else "not_run"
            exploit_replay_passed = er_status_str != "fail"

            inv_status = getattr(validation_results, "invariants", "not_run")
            invariants_passed = str(inv_status) in ("pass", "not_run")

            dc_status = getattr(validation_results, "diff_consistency", "pass")
            diff_consistency_passed = str(dc_status) == "pass"

            all_required_passed = bool(getattr(validation_results, "passed", False))
            warnings = tuple(getattr(validation_results, "validator_warnings", ()))

            failures_list: list[str] = []
            if not syntax_passed:
                failures_list.append("syntax_failed")
            elif syntax_raw == "tool_unavailable":
                # Propagate tool_unavailable for evaluator to downgrade to Tier 2.
                failures_list.append("syntax_tool_unavailable")
            if not static_passed:
                failures_list.append("static_failed")
            if not semantic_passed:
                failures_list.append("semantic_failed")
            if not patch_safety_passed:
                failures_list.append("patch_safety_failed")
            if not exploit_replay_passed:
                failures_list.append("exploit_replay_failed")
            if not invariants_passed:
                failures_list.append("invariants_failed")
            if not diff_consistency_passed:
                failures_list.append("diff_consistency_failed")

            # Extract exploit replay confidence from ExploitValidation if provided.
            exploit_replay_confidence: float | None = None
            if exploit_validation is not None:
                try:
                    exploit_replay_confidence = float(exploit_validation.confidence)
                except (AttributeError, TypeError, ValueError):
                    pass

            return ValidationSummary(
                syntax_passed=syntax_passed,
                syntax_tool_unavailable=(syntax_raw == "tool_unavailable"),
                static_passed=static_passed,
                semantic_passed=semantic_passed,
                patch_safety_passed=patch_safety_passed,
                exploit_replay_passed=exploit_replay_passed,
                exploit_replay_status=er_status_str,
                exploit_replay_confidence=exploit_replay_confidence,
                invariants_passed=invariants_passed,
                diff_consistency_passed=diff_consistency_passed,
                all_required_passed=all_required_passed,
                warnings=warnings,
                failures=tuple(failures_list),
            )
        except Exception:  # noqa: BLE001
            return ValidationSummary()


# ---------------------------------------------------------------------------
# FixCandidateSummary
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FixCandidateSummary:
    """Typed summary of a fix candidate for policy evaluation.

    ``source`` should be one of: "deterministic", "codemod", "llm",
    "manual", or "unknown".  LLM candidates must be explicitly marked
    ``source="llm"`` or ``generated_by="llm"``; unknown source must not
    reach Tier-1.
    """

    pattern_id: str | None = None
    fix_type: str | None = None
    source: str = "deterministic"
    generated_by: str | None = None
    language: str | None = None
    cwe: str | None = None
    severity: str | None = None
    finding_confidence: float | None = None
    base_pattern_confidence: float | None = None
    # Changed lines, excluding diff headers (---/+++/@@).
    diff_changed_lines: int | None = None
    files_touched: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_llm_generated(self) -> bool:
        """True when this candidate was generated by an LLM."""
        return (
            self.source in ("llm",)
            or str(self.generated_by or "").lower() == "llm"
            or str(self.metadata.get("generated_by", "")).lower() == "llm"
        )

    @property
    def is_bounded_llm(self) -> bool:
        """True when this candidate was generated by a bounded/hybrid LLM source."""
        return (
            self.source in ("bounded_llm", "hybrid_llm")
            or str(self.generated_by or "").lower() in ("bounded_llm", "hybrid_llm")
            or str(self.metadata.get("generated_by", "")).lower() in ("bounded_llm", "hybrid_llm")
            or str(self.metadata.get("patch_source", "")).lower() in ("bounded_llm", "hybrid_llm")
        )

    @property
    def simulation_passed(self) -> bool | None:
        """Whether the patch simulation passed, or None when not yet run."""
        val = self.metadata.get("simulation_passed")
        if val is None:
            return None
        return bool(val)

    @property
    def simulation_confidence(self) -> float:
        """Simulation confidence score, 0.0 when not available."""
        return float(self.metadata.get("simulation_confidence", 0.0))

    @property
    def has_patch(self) -> bool:
        """True when a patch exists (stored in metadata or assumed True)."""
        return bool(self.metadata.get("has_patch", True))

    @staticmethod
    def _count_diff_lines(diff: str) -> int:
        """Count changed lines excluding diff headers (same as tiering.py)."""
        count = 0
        for line in (diff or "").splitlines():
            if line.startswith(("---", "+++", "@@")):
                continue
            if line.startswith("+") or line.startswith("-"):
                count += 1
        return count

    @classmethod
    def from_existing_inputs(
        cls,
        *,
        pattern: Any = None,
        diff: str = "",
        ai_assisted: bool = False,
        exploit_type: Any = None,
        exploit_status: Any = None,
        severity: str | None = None,
        has_patch: bool = True,
        finding: dict[str, Any] | None = None,
    ) -> "FixCandidateSummary":
        """Build from the current assign_tier / score_confidence call arguments.

        Maps FixPattern fields and call-site arguments to a typed summary.
        Never crashes — returns safe defaults on any error.
        """
        try:
            pattern_id: str | None = None
            fix_type_str: str | None = None
            base_confidence: float | None = None
            language: str | None = None

            if pattern is not None:
                pattern_id = str(getattr(pattern, "id", "") or "") or None
                ft = getattr(pattern, "fix_type", None)
                if ft is not None:
                    fix_type_str = str(getattr(ft, "value", ft) or "") or None
                raw_base = getattr(pattern, "confidence_base", None)
                if raw_base is not None:
                    base_confidence = float(raw_base)
                raw_lang = getattr(pattern, "language", None)
                if raw_lang is not None:
                    language = str(raw_lang) or None

            # Determine source and generated_by.
            is_ai = ai_assisted or (fix_type_str or "").upper() == "AI_ONLY"
            if is_ai:
                source = "llm"
                generated_by: str | None = "llm"
            elif (fix_type_str or "").upper() == "HYBRID":
                source = "codemod"
                generated_by = None
            else:
                source = "deterministic"
                generated_by = None

            diff_lines: int | None = cls._count_diff_lines(diff) if diff else None

            exploit_type_str = ""
            if exploit_type is not None:
                exploit_type_str = str(getattr(exploit_type, "value", exploit_type) or "")

            exploit_status_str = ""
            if exploit_status is not None:
                exploit_status_str = str(getattr(exploit_status, "value", exploit_status) or "")

            sev = (severity or "").strip() or None
            cwe: str | None = None
            if finding:
                raw_cwe = str(finding.get("cwe", "") or "").strip()
                cwe = raw_cwe or None

            meta: dict[str, Any] = {
                "has_patch": has_patch,
                "exploit_type": exploit_type_str,
                "exploit_status": exploit_status_str,
            }

            # Count files actually touched by the diff instead of hardcoding 1.
            files_touched_count = 1
            if diff:
                try:
                    from project_analysis.Auto.diff_utils import count_diff_files

                    n = count_diff_files(diff)
                    if n > 0:
                        files_touched_count = n
                except Exception:
                    pass

            return cls(
                pattern_id=pattern_id,
                fix_type=fix_type_str,
                source=source,
                generated_by=generated_by,
                language=language,
                cwe=cwe,
                severity=sev,
                base_pattern_confidence=base_confidence,
                diff_changed_lines=diff_lines,
                files_touched=files_touched_count,
                metadata=meta,
            )
        except Exception:  # noqa: BLE001
            return cls(source="unknown", metadata={"has_patch": has_patch})


# ---------------------------------------------------------------------------
# ConfidenceAdjustment / ConfidenceDecision
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ConfidenceAdjustment:
    """A single scored adjustment to confidence with an explicit reason."""

    name: str
    delta: float
    reason: str


@dataclass(frozen=True)
class ConfidenceDecision:
    """Full confidence scoring decision with audit trail.

    ``score`` is clamped to [0.0, 1.0].  Every adjustment has an explicit
    reason string.  Capping is recorded in ``capped_by``.
    """

    score: float
    base_score: float
    adjustments: tuple[ConfidenceAdjustment, ...] = ()
    reasons: tuple[str, ...] = ()
    capped_by: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "base_score": self.base_score,
            "adjustments": [{"name": a.name, "delta": a.delta, "reason": a.reason} for a in self.adjustments],
            "reasons": list(self.reasons),
            "capped_by": list(self.capped_by),
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# SimulationResult — lightweight simulation outcome for policy contracts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SimulationResult:
    """Minimal simulation outcome used in policy-layer evaluations.

    This is the policy-contracts-layer representation of a simulation run.
    For the fuller LLM simulation model see ``llm/simulation.PatchSimulationResult``.

    ``simulation_passed=True`` means the simulation found the patch safe.
    ``checks_run`` lists the individual checks that were executed.
    """

    simulation_passed: bool = False
    checks_run: tuple[str, ...] = ()

    @classmethod
    def not_run(cls) -> "SimulationResult":
        """Return a SimulationResult representing a simulation that was never started."""
        return cls(simulation_passed=False, checks_run=())

    def to_dict(self) -> dict[str, Any]:
        return {
            "simulation_passed": self.simulation_passed,
            "checks_run": list(self.checks_run),
        }


# ---------------------------------------------------------------------------
# TierDecision
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TierDecision:
    """Full tier assignment decision with explicit stable reason strings.

    ``tier`` is one of "TIER_1", "TIER_2", or "TIER_3".
    ``reasons`` are stable string constants from policy/reasons.py.
    ``ci_required_for_final`` indicates that CI must pass before the Tier-1
    auto-merge is allowed to proceed (provisional Tier-1 gate).
    """

    tier: str
    reasons: tuple[str, ...] = ()
    confidence_score: float = 0.0
    required_human_review: bool = True
    ci_required_for_final: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "reasons": list(self.reasons),
            "confidence_score": self.confidence_score,
            "required_human_review": self.required_human_review,
            "ci_required_for_final": self.ci_required_for_final,
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# PolicyEvaluationContext (optional aggregation helper)
# ---------------------------------------------------------------------------


@dataclass
class PolicyEvaluationContext:
    """Aggregation context for a single finding's policy evaluation.

    Not frozen — accumulates results during the engine pipeline.
    Use when passing many objects separately becomes unwieldy.
    """

    candidate: FixCandidateSummary = field(default_factory=FixCandidateSummary)
    validation: ValidationSummary = field(default_factory=ValidationSummary)
    evidence: EvidenceSummary = field(default_factory=EvidenceSummary)
    confidence: ConfidenceDecision | None = None
    tier: TierDecision | None = None
    finding: Any | None = None
    fix_intent: Any | None = None
    patch_result: Any | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
