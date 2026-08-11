"""Unified patch generation pipeline for AutoFix.

Orchestrates an explicit cascade:
  1. Registry / codemod lookup — deterministic AST or regex patch via pattern.
  2. AST-first deterministic patch (internal to the codemod function).
  3. Regex fallback (when codemod reports engine=regex_fallback or has no AST patch).
  4. AST + regex hybrid fallback — AST locates the target region; a lightweight
     regex/text edit is applied within that region (still deterministic).
  5. Bounded LLM — policy-controlled, single-file, bounded scope; requires
     deterministic pattern anchor.  May reach Tier-1 after simulation.
  6. Hybrid / unknown-pattern LLM — policy-controlled, larger scope.
     May reach Tier-1 when ``AUTOFIX_ALLOW_HYBRID_LLM_TIER1`` and simulation pass.
  7. Advisory — no safe patch produced (Tier-3).

This module intentionally does NOT duplicate the existing
``patch_generator.py`` generators — it calls them through the same
interfaces.  The difference is that it:
  * returns a ``PatchGenerationTrace`` (models.py) with a full audit trail
  * maps codemod metadata (engine="ast"/"regex_fallback"/"ast_plus_regex") to ``PatchMethod``
  * is opt-in via ``AUTOFIX_PATCH_PIPELINE_V2=1`` (default enabled)

The engine calls ``generate_patch()`` and receives a PatchGenerationTrace.
The engine can then pick trace.selected to use as its PatchResult.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from project_analysis.Auto.models import (
    PatchAttemptResult,
    PatchGenerationTrace,
    PatchMethod,
    PatchSource,
)

# New granular PatchSource values (DETERMINISTIC_AST, DETERMINISTIC_REGEX,
# DETERMINISTIC_AST_REGEX_HYBRID) are accessed via PatchSource.<NAME>.value.

if TYPE_CHECKING:
    from project_analysis.Auto.codemods.base import PatchResult
    from project_analysis.Auto.models import FixPattern

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Feature flags
# ---------------------------------------------------------------------------

_PIPELINE_V2_ENV = "AUTOFIX_PATCH_PIPELINE_V2"


def pipeline_v2_enabled() -> bool:
    """Return True when the v2 pipeline is enabled (default: True)."""
    val = os.getenv(_PIPELINE_V2_ENV, "1").strip().lower()
    return val not in ("0", "false", "no")


def repair_loop_v2_enabled() -> bool:
    """AUTOFIX_LLM_REPAIR_LOOP_V2 — default: True.

    When True, bounded/hybrid LLM stages use the two-agent repair loop v2
    (PatchAgent + SimulationAgent, max 2 cycles) instead of the legacy
    LLMPipeline / BoundedLLMPatchGenerator path.  Set to "0" to restore the
    legacy behaviour without touching other pipeline stages.
    """
    return os.getenv("AUTOFIX_LLM_REPAIR_LOOP_V2", "1").strip().lower() not in ("0", "false", "no")


# ---------------------------------------------------------------------------
# Policy helpers
# ---------------------------------------------------------------------------


def _allow_bounded_llm_tier1() -> bool:
    return os.getenv("AUTOFIX_ALLOW_BOUNDED_LLM_TIER1", "1").strip().lower() in ("1", "true", "yes")


def _allow_hybrid_llm() -> bool:
    """Whether hybrid LLM is allowed at all (any tier)."""
    return os.getenv("AUTOFIX_ENABLE_LLM_PATCHING", "1").strip().lower() in ("1", "true", "yes")


def _allow_bounded_llm() -> bool:
    return os.getenv("AUTOFIX_ENABLE_LLM_PATCHING", "1").strip().lower() in ("1", "true", "yes")


def _count_changed_lines(diff: str) -> int:
    count = 0
    for line in diff.splitlines():
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith(("+", "-")):
            count += 1
    return count


def _count_changed_files(diff: str) -> int:
    return sum(1 for line in diff.splitlines() if line.startswith("+++ "))


# ---------------------------------------------------------------------------
# Internal: map codemod PatchResult metadata → PatchMethod
# ---------------------------------------------------------------------------


def _patch_method_from_metadata(metadata: dict[str, Any]) -> PatchMethod:
    """Infer PatchMethod from the metadata dict returned by a codemod."""
    engine = str(metadata.get("engine", "") or "").lower()
    patch_method = str(metadata.get("patch_method", "") or "").lower()
    patch_source = str(metadata.get("patch_source", "") or "").lower()
    generated_by = str(metadata.get("generated_by", "") or "").lower()

    # Explicit patch_method field takes priority (new wrappers set this)
    if patch_method:
        try:
            return PatchMethod(patch_method)
        except ValueError:
            pass

    # Fall back to engine / patch_source heuristics
    if engine in ("ast",):
        return PatchMethod.AST
    if engine in ("ast_plus_regex",):
        return PatchMethod.AST_PLUS_REGEX
    if engine in ("regex_fallback", "regex", "legacy"):
        return PatchMethod.REGEX_FALLBACK
    if patch_source in ("bounded_llm",) or generated_by in ("bounded_llm",):
        return PatchMethod.BOUNDED_LLM
    if patch_source in ("hybrid_llm", "llm") or generated_by in ("llm",):
        return PatchMethod.HYBRID_LLM
    if patch_source in ("advisory",):
        return PatchMethod.ADVISORY

    # Default: assume regex-based if we got a result at all
    return PatchMethod.REGEX_FALLBACK


def _patch_result_to_attempt(result: "PatchResult", method: PatchMethod) -> PatchAttemptResult:
    """Convert a codemod PatchResult to a PatchAttemptResult."""
    changed_lines = _count_changed_lines(result.diff) if result.diff else 0
    changed_files = _count_changed_files(result.diff) if result.diff else 0
    return PatchAttemptResult(
        method=method,
        success=result.success and bool(result.diff.strip()),
        diff=result.diff,
        original_code=result.original_code,
        modified_code=result.modified_code,
        changed_lines=changed_lines,
        changed_files=changed_files,
        failure_reason="" if result.success else str(result.metadata.get("reason", "")),
        metadata=dict(result.metadata),
    )


# ---------------------------------------------------------------------------
# Internal: wrap a PatchGenerationResult → PatchAttemptResult
# ---------------------------------------------------------------------------


def _pgr_to_attempt(pgr: Any, method: PatchMethod) -> PatchAttemptResult:
    """Convert a PatchGenerationResult (from patch_generator.py) to PatchAttemptResult."""
    success = getattr(pgr, "success", False) and bool(getattr(pgr, "diff", "").strip())
    return PatchAttemptResult(
        method=method,
        success=success,
        diff=getattr(pgr, "diff", ""),
        original_code=getattr(pgr, "original_code", ""),
        modified_code=getattr(pgr, "modified_code", ""),
        changed_lines=getattr(pgr, "changed_lines", 0),
        changed_files=getattr(pgr, "changed_files", 0),
        failure_reason=getattr(pgr, "reason", "") if not success else "",
        metadata=dict(getattr(pgr, "metadata", {}) or {}),
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


@dataclass
class PipelineContext:
    """Input context for the patch generation pipeline."""

    pattern: "FixPattern | None"
    finding: dict[str, Any]
    source_file: Path
    file_content: str
    language: str
    project_id: int = 0
    fix_intent: Any | None = None
    ai_reasoner: Any | None = None
    llm_gateway: Any | None = None
    # Passed down to LLM generators for bounded-scope checks
    extra_metadata: dict[str, Any] = field(default_factory=dict)


def generate_patch(ctx: PipelineContext) -> PatchGenerationTrace:
    """Explicit cascade: registry/codemod → AST → regex → AST+regex hybrid →
    bounded LLM → hybrid/unknown-pattern LLM → advisory.

    Always returns a PatchGenerationTrace.  Never raises.
    """
    finding_id = str(ctx.finding.get("id", "") or "")
    pattern_id = getattr(ctx.pattern, "id", "") or ""
    language = ctx.language

    attempts: list[PatchAttemptResult] = []
    selected: PatchAttemptResult | None = None

    # ------------------------------------------------------------------
    # Stage 1: Registry / codemod lookup — deterministic AST or regex patch.
    # The codemod function internally tries AST first, then regex fallback,
    # and reports the engine used in metadata (engine="ast"/"regex_fallback"/
    # "ast_plus_regex").
    # ------------------------------------------------------------------
    if ctx.pattern is not None and ctx.pattern.codemod_function is not None:
        codemod_attempt = _run_codemod_stage(ctx)
        if codemod_attempt is not None:
            attempts.append(codemod_attempt)
            if codemod_attempt.success:
                selected = codemod_attempt
                method = codemod_attempt.method
                logger.debug(
                    "patch_pipeline: codemod success [%s] for %s (pattern=%s)",
                    method.value,
                    ctx.source_file.name,
                    pattern_id,
                )
                return _make_trace(finding_id, pattern_id, language, selected, attempts, method)
    else:
        # No registered codemod: record a no_codemod attempt and fall through
        # to LLM stages.
        attempts.append(
            PatchAttemptResult(
                method=PatchMethod.ADVISORY,
                success=False,
                failure_reason="no_codemod_function",
            )
        )

    # ------------------------------------------------------------------
    # Stage 2: AST + Regex hybrid fallback (deterministic, no LLM).
    # Attempted when the codemod exists but produced no successful patch.
    # AST locates the vulnerable region; a targeted regex/text edit is
    # applied within that region only.
    # ------------------------------------------------------------------
    if ctx.pattern is not None and ctx.pattern.codemod_function is not None:
        hybrid_det_attempt = _run_ast_regex_hybrid_stage(ctx)
        if hybrid_det_attempt is not None:
            attempts.append(hybrid_det_attempt)
            if hybrid_det_attempt.success:
                selected = hybrid_det_attempt
                logger.info(
                    "patch_pipeline: ast_regex_hybrid success for %s (pattern=%s)",
                    ctx.source_file.name,
                    pattern_id,
                )
                return _make_trace(finding_id, pattern_id, language, selected, attempts, PatchMethod.AST_PLUS_REGEX)

    # ------------------------------------------------------------------
    # Stage 3: Bounded LLM (requires pattern anchor + policy).
    # Only attempted when a registry pattern matched (deterministic anchor).
    # May reach Tier-1 if simulation passes and policy allows.
    # ------------------------------------------------------------------
    if _allow_bounded_llm() and ctx.pattern is not None and _has_llm_capability(ctx):
        bounded_attempt = _run_bounded_llm_stage(ctx)
        if bounded_attempt is not None:
            attempts.append(bounded_attempt)
            if bounded_attempt.success:
                selected = bounded_attempt
                logger.info(
                    "patch_pipeline: bounded_llm success for %s (pattern=%s)",
                    ctx.source_file.name,
                    pattern_id,
                )
                return _make_trace(finding_id, pattern_id, language, selected, attempts, PatchMethod.BOUNDED_LLM)

    # ------------------------------------------------------------------
    # Stage 4: Hybrid / unknown-pattern LLM (policy-controlled).
    # Used when no registry/codemod match or all deterministic stages failed.
    # May reach Tier-1 when AUTOFIX_ALLOW_HYBRID_LLM_TIER1 and simulation pass.
    # ------------------------------------------------------------------
    if _allow_hybrid_llm() and _has_llm_capability(ctx):
        hybrid_attempt = _run_hybrid_llm_stage(ctx)
        if hybrid_attempt is not None:
            attempts.append(hybrid_attempt)
            if hybrid_attempt.success:
                selected = hybrid_attempt
                logger.info(
                    "patch_pipeline: hybrid_llm success for %s (pattern=%s)",
                    ctx.source_file.name,
                    pattern_id,
                )
                return _make_trace(finding_id, pattern_id, language, selected, attempts, PatchMethod.HYBRID_LLM)

    # ------------------------------------------------------------------
    # Stage 5: Advisory — all stages exhausted.
    # ------------------------------------------------------------------
    logger.debug(
        "patch_pipeline: all stages exhausted for %s (pattern=%s) — advisory",
        ctx.source_file.name,
        pattern_id,
    )
    advisory = PatchAttemptResult(
        method=PatchMethod.ADVISORY,
        success=False,
        failure_reason="all_stages_exhausted",
    )
    attempts.append(advisory)
    return _make_trace(finding_id, pattern_id, language, None, attempts, PatchMethod.ADVISORY)


# ---------------------------------------------------------------------------
# Private: stage runners
# ---------------------------------------------------------------------------


def _run_codemod_stage(ctx: PipelineContext) -> PatchAttemptResult | None:
    """Run the pattern's codemod_function and map result to PatchAttemptResult."""
    assert ctx.pattern is not None and ctx.pattern.codemod_function is not None
    try:
        result: PatchResult = ctx.pattern.codemod_function(
            str(ctx.source_file),
            ctx.finding,
            {"project_id": ctx.project_id},
        )
    except Exception as exc:
        logger.debug(
            "patch_pipeline: codemod raised for %s [%s]: %s",
            ctx.source_file.name,
            getattr(ctx.pattern, "id", "?"),
            exc,
        )
        return PatchAttemptResult(
            method=PatchMethod.REGEX_FALLBACK,
            success=False,
            failure_reason=f"codemod_exception:{type(exc).__name__}",
            metadata={"exception": str(exc)[:200]},
        )

    method = _patch_method_from_metadata(result.metadata)
    return _patch_result_to_attempt(result, method)


def _has_llm_capability(ctx: PipelineContext) -> bool:
    """True when at least one LLM backend is available."""
    return ctx.ai_reasoner is not None or ctx.llm_gateway is not None


def _run_ast_regex_hybrid_stage(ctx: PipelineContext) -> PatchAttemptResult | None:
    """Deterministic AST-locate + regex-edit hybrid fallback.

    Strategy: use the codemod's AST parser (if available for the language) to
    identify the exact line range of the vulnerable construct, then apply a
    targeted regex substitution within that range only.  This is still fully
    deterministic — no LLM is involved.

    Returns None when this stage is not applicable (no AST parser available,
    no location hint from the finding, or the hybrid attempt fails).
    """
    try:
        import re as _re

        locations = ctx.finding.get("locations") or []
        if not locations:
            return None

        first_loc = locations[0] if isinstance(locations[0], dict) else {}
        lines_hint = str(first_loc.get("lines", "") or "").strip()
        match = _re.match(r"^\s*(\d+)\s*-\s*(\d+)\s*$", lines_hint)
        if not match:
            return None

        start_line = max(1, int(match.group(1)))
        end_line = max(start_line, int(match.group(2)))

        source_lines = ctx.file_content.splitlines(keepends=True)
        if start_line > len(source_lines):
            return None

        # Build a fix_intent hint to constrain the regex to the vulnerable window.
        fix_intent = ctx.fix_intent
        constraint = fix_intent.to_dict().get("action") if fix_intent and hasattr(fix_intent, "to_dict") else None

        # For now, delegate to the codemod with explicit line-range metadata
        # injected into the finding so the codemod can narrow its scope.
        if ctx.pattern is None or ctx.pattern.codemod_function is None:
            return None

        # Run codemod with location-narrowed hint
        finding_with_hint = dict(ctx.finding)
        finding_with_hint["_ast_regex_hybrid"] = True
        finding_with_hint["_hybrid_start_line"] = start_line
        finding_with_hint["_hybrid_end_line"] = end_line
        if constraint:
            finding_with_hint["_hybrid_constraint"] = constraint

        try:
            result = ctx.pattern.codemod_function(
                str(ctx.source_file),
                finding_with_hint,
                {"project_id": ctx.project_id, "ast_regex_hybrid": True},
            )
        except Exception as exc:
            logger.debug(
                "patch_pipeline: ast_regex_hybrid codemod raised for %s: %s",
                ctx.source_file.name,
                exc,
            )
            return None

        if not result.success or not result.diff.strip():
            return None

        changed_lines = _count_changed_lines(result.diff)
        changed_files = _count_changed_files(result.diff)
        meta = dict(result.metadata)
        meta["patch_source"] = PatchSource.DETERMINISTIC_AST_REGEX_HYBRID.value
        meta["patch_method"] = PatchMethod.AST_PLUS_REGEX.value
        meta["hybrid_start_line"] = start_line
        meta["hybrid_end_line"] = end_line

        return PatchAttemptResult(
            method=PatchMethod.AST_PLUS_REGEX,
            success=True,
            diff=result.diff,
            original_code=result.original_code,
            modified_code=result.modified_code,
            changed_lines=changed_lines,
            changed_files=changed_files,
            metadata=meta,
        )
    except Exception as exc:
        logger.debug("patch_pipeline: ast_regex_hybrid stage raised: %s", exc)
        return None


def _run_repair_loop_v2_stage(
    ctx: PipelineContext,
    method: "PatchMethod",
) -> PatchAttemptResult | None:
    """Run the two-agent repair loop v2 (PatchAgent + SimulationAgent).

    Shared by bounded_llm and hybrid_llm stages when
    AUTOFIX_LLM_REPAIR_LOOP_V2=1 and a real gateway is present.

    Returns a PatchAttemptResult that carries v2 metadata including
    simulation_passed (tier1_eligible) so the engine can drive tiering.
    """
    try:
        from project_analysis.Auto.llm.repair_loop_v2 import run_repair_loop_v2
        from project_analysis.Auto.validators import run_strict_validation

        def _validate_fn(lang: str, orig: str, mod: str, diff: str, finding: dict[str, Any]) -> Any:
            return run_strict_validation(
                language=lang,
                original_code=orig,
                modified_code=mod,
                diff=diff,
                finding=finding,
            )

        result = run_repair_loop_v2(
            finding=ctx.finding,
            source_code=ctx.file_content,
            source_file=ctx.source_file,
            language=ctx.language,
            gateway=ctx.llm_gateway,
            fix_intent=ctx.fix_intent,
            validate_fn=_validate_fn,
        )

        if not result.success or not result.diff.strip():
            return PatchAttemptResult(
                method=method,
                success=False,
                failure_reason=result.failure_reason or "repair_loop_v2_no_patch",
                metadata=result.to_metadata_dict(),
            )

        changed_lines = _count_changed_lines(result.diff)
        changed_files = _count_changed_files(result.diff)

        metadata: dict[str, Any] = {
            **result.to_metadata_dict(),
            "patch_method": method.value,
            # simulation_passed drives FixCandidateSummary in the engine
            "simulation_passed": result.tier1_eligible,
        }

        return PatchAttemptResult(
            method=method,
            success=True,
            diff=result.diff,
            original_code=ctx.file_content,
            modified_code=_apply_diff_safe(ctx.file_content, result.diff),
            changed_lines=changed_lines,
            changed_files=changed_files,
            metadata=metadata,
        )
    except Exception as exc:
        logger.warning("patch_pipeline: repair_loop_v2 raised: %s", exc)
        return PatchAttemptResult(
            method=method,
            success=False,
            failure_reason=f"repair_loop_v2_exception:{type(exc).__name__}",
        )


def _apply_diff_safe(original_code: str, diff: str) -> str:
    """Apply unified diff and return modified code, or original on failure."""
    try:
        from project_analysis.Auto.diff_utils import apply_unified_diff

        return apply_unified_diff(original_code, diff) or original_code
    except Exception:
        return original_code


def _run_bounded_llm_stage(ctx: PipelineContext) -> PatchAttemptResult | None:
    """Run the bounded LLM stage.

    When AUTOFIX_LLM_REPAIR_LOOP_V2=1 (default) and a real gateway is
    available, use the two-agent repair loop v2 (PatchAgent +
    SimulationAgent).  Otherwise fall back to BoundedLLMPatchGenerator.
    """
    if repair_loop_v2_enabled() and ctx.llm_gateway is not None:
        return _run_repair_loop_v2_stage(ctx, method=PatchMethod.BOUNDED_LLM)

    # Legacy BoundedLLMPatchGenerator path
    try:
        from project_analysis.Auto.patch_generator import BoundedLLMPatchGenerator

        gen = BoundedLLMPatchGenerator(
            ai_reasoner=ctx.ai_reasoner,
            project_id=ctx.project_id,
        )
        pgr = gen.generate(
            finding=ctx.finding,
            source_file=ctx.source_file,
            file_content=ctx.file_content,
            pattern=ctx.pattern,
            fix_intent=ctx.fix_intent,
            language=ctx.language,
        )
        return _pgr_to_attempt(pgr, PatchMethod.BOUNDED_LLM)
    except Exception as exc:
        logger.debug("patch_pipeline: bounded_llm raised: %s", exc)
        return PatchAttemptResult(
            method=PatchMethod.BOUNDED_LLM,
            success=False,
            failure_reason=f"bounded_llm_exception:{type(exc).__name__}",
        )


def _run_hybrid_llm_stage(ctx: PipelineContext) -> PatchAttemptResult | None:
    """Run the hybrid LLM fallback.

    When AUTOFIX_LLM_REPAIR_LOOP_V2=1 (default) and a real gateway is
    available, use the two-agent repair loop v2.  Otherwise fall back to
    the legacy LLMPipeline / ai_reasoner path.
    """
    if repair_loop_v2_enabled() and ctx.llm_gateway is not None:
        return _run_repair_loop_v2_stage(ctx, method=PatchMethod.HYBRID_LLM)

    # Prefer the LLM gateway pipeline when available (legacy)
    if ctx.llm_gateway is not None:
        return _run_llm_gateway_stage(ctx)

    # Fall back to AI reasoner
    if ctx.ai_reasoner is None:
        return None
    try:
        ai_input = dict(ctx.finding)
        ai_input["_autofix_language"] = ctx.language
        ai_input["_autofix_file_path"] = ctx.source_file.as_posix()
        ai_input["_autofix_hybrid_mode"] = True
        if ctx.fix_intent is not None and hasattr(ctx.fix_intent, "to_dict"):
            ai_input["_fix_intent"] = ctx.fix_intent.to_dict()

        suggestion = ctx.ai_reasoner.generate_patch_with_ai_sync(
            finding=ai_input,
            file_content=ctx.file_content,
        )
        if not suggestion or not suggestion.get("diff", "").strip():
            return PatchAttemptResult(
                method=PatchMethod.HYBRID_LLM,
                success=False,
                failure_reason="hybrid_llm_empty_diff",
            )
        diff = str(suggestion["diff"])
        changed_lines = _count_changed_lines(diff)
        changed_files = _count_changed_files(diff)
        try:
            from project_analysis.Auto.diff_utils import apply_unified_diff

            modified = apply_unified_diff(ctx.file_content, diff) or ""
        except Exception:
            modified = ""
        return PatchAttemptResult(
            method=PatchMethod.HYBRID_LLM,
            success=bool(diff.strip()),
            diff=diff,
            original_code=ctx.file_content,
            modified_code=modified,
            changed_lines=changed_lines,
            changed_files=changed_files,
            metadata={
                "patch_source": PatchSource.HYBRID_LLM.value,
                "ai_explanation": str(suggestion.get("explanation", "")),
                "ai_confidence": float(suggestion.get("confidence", 0.0)),
                "llm_model": suggestion.get("llm_model", ""),
                "generated_by": "llm",
            },
        )
    except Exception as exc:
        logger.debug("patch_pipeline: hybrid_llm_ai_reasoner raised: %s", exc)
        return PatchAttemptResult(
            method=PatchMethod.HYBRID_LLM,
            success=False,
            failure_reason=f"hybrid_llm_exception:{type(exc).__name__}",
        )


def _run_llm_gateway_stage(ctx: PipelineContext) -> PatchAttemptResult | None:
    """Run the structured LLM pipeline via LLMGateway."""
    try:
        from project_analysis.Auto.llm.pipeline import LLMPipeline

        pipeline = LLMPipeline(gateway=ctx.llm_gateway)
        validate_fn = None
        try:
            from project_analysis.Auto.validators import run_strict_validation

            def validate_fn(lang: str, orig: str, mod: str, diff: str, finding: dict[str, Any]) -> Any:  # type: ignore[misc]
                return run_strict_validation(
                    language=lang,
                    original_code=orig,
                    modified_code=mod,
                    diff=diff,
                    finding=finding,
                )
        except ImportError:
            pass

        decision = pipeline.run(
            finding=ctx.finding,
            file_content=ctx.file_content,
            source_path=ctx.source_file,
            language=ctx.language,
            fix_intent=ctx.fix_intent,
            validate_fn=validate_fn,
        )
        if decision is None:
            return PatchAttemptResult(
                method=PatchMethod.HYBRID_LLM,
                success=False,
                failure_reason="llm_gateway_no_decision",
            )
        legacy = decision.to_legacy_patch()
        if legacy is None:
            return PatchAttemptResult(
                method=PatchMethod.HYBRID_LLM,
                success=False,
                failure_reason="llm_gateway_no_candidate",
            )
        diff = str(legacy.get("diff", ""))
        if not diff.strip():
            return PatchAttemptResult(
                method=PatchMethod.HYBRID_LLM,
                success=False,
                failure_reason="llm_gateway_empty_diff",
            )
        changed_lines = _count_changed_lines(diff)
        changed_files = _count_changed_files(diff)
        try:
            from project_analysis.Auto.diff_utils import apply_unified_diff

            modified = apply_unified_diff(ctx.file_content, diff) or ""
        except Exception:
            modified = ""
        return PatchAttemptResult(
            method=PatchMethod.HYBRID_LLM,
            success=True,
            diff=diff,
            original_code=ctx.file_content,
            modified_code=modified,
            changed_lines=changed_lines,
            changed_files=changed_files,
            metadata={
                "patch_source": PatchSource.HYBRID_LLM.value,
                "ai_explanation": str(legacy.get("explanation", "")),
                "ai_confidence": float(legacy.get("confidence", 0.0)),
                "llm_model": legacy.get("llm_model", ""),
                "generated_by": "llm",
                "patch_source_detail": "llm_gateway",
            },
        )
    except ImportError:
        # LLM pipeline module not available — fallback to ai_reasoner stage
        return _run_hybrid_llm_ai_reasoner_only(ctx)
    except Exception as exc:
        logger.debug("patch_pipeline: llm_gateway stage raised: %s", exc)
        return PatchAttemptResult(
            method=PatchMethod.HYBRID_LLM,
            success=False,
            failure_reason=f"llm_gateway_exception:{type(exc).__name__}",
        )


def _run_hybrid_llm_ai_reasoner_only(ctx: PipelineContext) -> PatchAttemptResult | None:
    """Fallback when LLMPipeline is unavailable but ai_reasoner exists."""
    if ctx.ai_reasoner is None:
        return None
    return _run_hybrid_llm_stage(ctx)  # will use ai_reasoner path


# ---------------------------------------------------------------------------
# Private: build trace
# ---------------------------------------------------------------------------


def _make_trace(
    finding_id: str,
    pattern_id: str,
    language: str,
    selected: PatchAttemptResult | None,
    attempts: list[PatchAttemptResult],
    final_method: PatchMethod,
) -> PatchGenerationTrace:
    has_patch = selected is not None and selected.success and bool(selected.diff.strip())
    return PatchGenerationTrace(
        finding_id=finding_id,
        pattern_id=pattern_id,
        language=language,
        selected=selected,
        attempts=tuple(attempts),
        final_method=final_method,
        has_patch=has_patch,
    )


# ---------------------------------------------------------------------------
# Conversion helpers: trace → PatchResult (for engine compatibility)
# ---------------------------------------------------------------------------


def trace_to_patch_result(trace: PatchGenerationTrace) -> "PatchResult":
    """Convert a PatchGenerationTrace back to a PatchResult for the engine."""
    from project_analysis.Auto.codemods.base import PatchResult

    if trace.selected is None or not trace.selected.success:
        return PatchResult(
            original_code="",
            modified_code="",
            diff="",
            success=False,
            metadata={
                "reason": "pipeline_no_patch",
                "patch_method": trace.final_method.value,
                "pipeline_attempts": [a.to_dict() for a in trace.attempts],
            },
        )
    sel = trace.selected
    meta = dict(sel.metadata)
    meta["patch_method"] = trace.final_method.value
    meta["patch_source"] = _method_to_patch_source(trace.final_method)
    meta["pipeline_attempts"] = [a.to_dict() for a in trace.attempts]
    return PatchResult(
        original_code=sel.original_code,
        modified_code=sel.modified_code,
        diff=sel.diff,
        success=True,
        metadata=meta,
    )


def _method_to_patch_source(method: PatchMethod) -> str:
    """Map PatchMethod to the PatchSource value string."""
    mapping = {
        PatchMethod.AST: PatchSource.DETERMINISTIC_AST.value,
        PatchMethod.AST_PLUS_REGEX: PatchSource.DETERMINISTIC_AST_REGEX_HYBRID.value,
        PatchMethod.REGEX_FALLBACK: PatchSource.DETERMINISTIC_REGEX.value,
        PatchMethod.BOUNDED_LLM: PatchSource.BOUNDED_LLM.value,
        PatchMethod.HYBRID_LLM: PatchSource.HYBRID_LLM.value,
        PatchMethod.ADVISORY: PatchSource.ADVISORY.value,
    }
    return mapping.get(method, PatchSource.ADVISORY.value)
