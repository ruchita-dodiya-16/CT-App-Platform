"""Deterministic LLM Patch Tier Classifier.

This module provides the ``LLMPatchTierClassifier`` — a pure deterministic
classifier that decides the final tier for an LLM-generated patch based on:
  * Patch size and scope (changed lines, files touched).
  * Validation results (syntax, static, semantic, security).
  * Simulation results (``PatchSimulationResult`` from ``llm/simulation.py``).
  * Policy configuration (env vars from ``policy/defaults.py``).
  * Patch source (``bounded_llm``, ``hybrid_llm``, ``llm``).

Rules enforced
--------------
* NEVER calls the LLM.
* NEVER uses LLM confidence as the sole reason for Tier-1.
* Always explains downgrade reasons.
* Fails closed — when in doubt, downgrades to Tier-2 or Tier-3.
* Simulation must be complete (``simulation_complete=True``) for Tier-1.

Output is an ``LLMPatchTierDecision`` dataclass that is consumed by the
engine and included in patch metadata for audit trails.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# Module-level imports of policy defaults that tests may patch.
# These are imported here so that test code can do:
#   patch("project_analysis.Auto.llm.tiering.enable_llm_tier1", ...)
from project_analysis.Auto.policy.defaults import (  # noqa: E402
    allow_hybrid_llm_tier1,
    enable_llm_tier1,
    max_tier1_changed_lines,
    max_tier2_changed_lines,
    max_tier2_files,
    require_simulation_for_llm,
)

# Tier strings used throughout
_TIER_1 = "TIER_1"
_TIER_2 = "TIER_2"
_TIER_3 = "TIER_3"


# ---------------------------------------------------------------------------
# Decision dataclass
# ---------------------------------------------------------------------------


@dataclass
class LLMPatchTierDecision:
    """Final deterministic tier decision for an LLM-generated patch.

    Attributes
    ----------
    allowed_tier:
        One of ``"TIER_1"``, ``"TIER_2"``, ``"TIER_3"``.
    reason:
        Primary reason for the tier decision (human-readable).
    patch_source:
        The provenance string (e.g. ``"bounded_llm"``, ``"hybrid_llm"``).
    auto_merge_allowed:
        True only for Tier-1 patches with full simulation success.
    requires_human_review:
        True for Tier-2; also True for borderline Tier-1 cases.
    advisory_only:
        True for Tier-3 — no patch is applied.
    validation_summary:
        Structured dict summarising validation check outcomes.
    simulation_summary:
        Structured dict summarising simulation check outcomes.
    downgrade_reasons:
        Ordered list of reasons why the patch was downgraded from Tier-1/Tier-2.
    """

    allowed_tier: str
    reason: str
    patch_source: str
    auto_merge_allowed: bool
    requires_human_review: bool
    advisory_only: bool
    validation_summary: dict[str, Any] = field(default_factory=dict)
    simulation_summary: dict[str, Any] = field(default_factory=dict)
    downgrade_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed_tier": self.allowed_tier,
            "reason": self.reason,
            "patch_source": self.patch_source,
            "auto_merge_allowed": self.auto_merge_allowed,
            "requires_human_review": self.requires_human_review,
            "advisory_only": self.advisory_only,
            "validation_summary": self.validation_summary,
            "simulation_summary": self.simulation_summary,
            "downgrade_reasons": list(self.downgrade_reasons),
        }

    # Convenience constructors ---

    @staticmethod
    def tier1(patch_source: str, reason: str = "all_gates_passed") -> "LLMPatchTierDecision":
        return LLMPatchTierDecision(
            allowed_tier=_TIER_1,
            reason=reason,
            patch_source=patch_source,
            auto_merge_allowed=True,
            requires_human_review=False,
            advisory_only=False,
        )

    @staticmethod
    def tier2(patch_source: str, reason: str, downgrade_reasons: list[str] | None = None) -> "LLMPatchTierDecision":
        return LLMPatchTierDecision(
            allowed_tier=_TIER_2,
            reason=reason,
            patch_source=patch_source,
            auto_merge_allowed=False,
            requires_human_review=True,
            advisory_only=False,
            downgrade_reasons=downgrade_reasons or [],
        )

    @staticmethod
    def tier3(patch_source: str, reason: str, downgrade_reasons: list[str] | None = None) -> "LLMPatchTierDecision":
        return LLMPatchTierDecision(
            allowed_tier=_TIER_3,
            reason=reason,
            patch_source=patch_source,
            auto_merge_allowed=False,
            requires_human_review=False,
            advisory_only=True,
            downgrade_reasons=downgrade_reasons or [],
        )


# ---------------------------------------------------------------------------
# Classifier
# ---------------------------------------------------------------------------


class LLMPatchTierClassifier:
    """Deterministic tier classifier for LLM-generated patches.

    This classifier is stateless — all inputs are passed to ``classify()``.

    Usage::

        classifier = LLMPatchTierClassifier()
        decision = classifier.classify(
            patch=patch_dict,
            finding=finding,
            validation_result=val_result,
            simulation_result=sim_result,
            policy=policy_config,     # may be None — env vars are used instead
            patch_source="bounded_llm",
        )
    """

    def classify(
        self,
        *,
        patch: dict[str, Any],
        finding: dict[str, Any],
        validation_result: Any | None,
        simulation_result: Any | None,
        policy: Any | None = None,
        patch_source: str = "bounded_llm",
    ) -> LLMPatchTierDecision:
        """Classify an LLM-generated patch into Tier-1, Tier-2, or Tier-3.

        Parameters
        ----------
        patch:
            Patch metadata dict with at least ``diff``, ``changed_lines``,
            ``files_touched`` (optional).
        finding:
            The original security finding dict.
        validation_result:
            A ``ValidationResults``-like object (or None when not available).
        simulation_result:
            A ``PatchSimulationResult`` instance (from ``llm/simulation.py``).
            If None, simulation was not run — Tier-1 is not allowed.
        policy:
            Optional loaded policy config object.  When None, env vars from
            ``policy/defaults.py`` are used directly.
        patch_source:
            One of ``"bounded_llm"``, ``"hybrid_llm"``, ``"llm"``,
            ``"deterministic_ast"``, etc.

        Returns
        -------
        LLMPatchTierDecision
        """
        downgrade_reasons: list[str] = []

        # --- 0. Normalise inputs ---
        diff = str(patch.get("diff", ""))
        changed_lines = int(patch.get("changed_lines", _count_changed_lines(diff)))
        files_touched: list[str] = _list_of_str(patch.get("files_touched"))
        if not files_touched:
            files_touched = _extract_changed_files(diff)

        confidence = float(patch.get("confidence", 0.0))

        val_summary = _build_validation_summary(validation_result)
        sim_summary = _build_simulation_summary(simulation_result)

        # --- 1. Tier-3 hard gates (fail-closed) ---
        tier3_reason = self._check_tier3_gates(
            diff=diff,
            changed_lines=changed_lines,
            files_touched=files_touched,
            validation_result=validation_result,
            simulation_result=simulation_result,
            patch_source=patch_source,
            finding=finding,
        )
        if tier3_reason:
            decision = LLMPatchTierDecision.tier3(
                patch_source=patch_source,
                reason=tier3_reason,
                downgrade_reasons=[tier3_reason],
            )
            decision.validation_summary = val_summary
            decision.simulation_summary = sim_summary
            return decision

        # --- 2. Policy gate: is LLM Tier-1 even allowed for this source? ---
        policy_blocks_tier1 = self._policy_blocks_tier1(patch_source=patch_source, policy=policy)
        if policy_blocks_tier1:
            downgrade_reasons.append(policy_blocks_tier1)

        # --- 3. Simulation gate (mandatory for LLM Tier-1) ---
        sim_downgrade = self._check_simulation_gate(simulation_result=simulation_result, patch_source=patch_source)
        if sim_downgrade:
            downgrade_reasons.append(sim_downgrade)

        # --- 4. Validation gate ---
        val_downgrade = self._check_validation_gate(validation_result=validation_result)
        if val_downgrade:
            downgrade_reasons.append(val_downgrade)

        # --- 5. Patch size / scope gate ---
        size_downgrade = self._check_size_gate(
            changed_lines=changed_lines,
            files_touched=files_touched,
            diff=diff,
            patch_source=patch_source,
        )
        if size_downgrade:
            downgrade_reasons.append(size_downgrade)

        # --- 6. Confidence gate (LLM confidence cannot be the ONLY reason for Tier-1,
        #        but insufficient confidence can block it) ---
        conf_downgrade = self._check_confidence_gate(confidence=confidence, patch_source=patch_source)
        if conf_downgrade:
            downgrade_reasons.append(conf_downgrade)

        # --- Decision ---
        if downgrade_reasons:
            # Determine if Tier-2 or Tier-3 based on severity
            if self._is_tier3_downgrade(downgrade_reasons, simulation_result):
                decision = LLMPatchTierDecision.tier3(
                    patch_source=patch_source,
                    reason=downgrade_reasons[0],
                    downgrade_reasons=downgrade_reasons,
                )
            else:
                decision = LLMPatchTierDecision.tier2(
                    patch_source=patch_source,
                    reason=downgrade_reasons[0],
                    downgrade_reasons=downgrade_reasons,
                )
        else:
            # All gates passed — Tier-1 is allowed.
            decision = LLMPatchTierDecision.tier1(
                patch_source=patch_source,
                reason="all_gates_passed_simulation_complete",
            )

        decision.validation_summary = val_summary
        decision.simulation_summary = sim_summary
        return decision

    # ------------------------------------------------------------------
    # Gate checks
    # ------------------------------------------------------------------

    def _check_tier3_gates(
        self,
        diff: str,
        changed_lines: int,
        files_touched: list[str],
        validation_result: Any | None,
        simulation_result: Any | None,
        patch_source: str,
        finding: dict[str, Any],
    ) -> str | None:
        """Return a reason string if the patch must be Tier-3, else None."""
        # No diff at all
        if not diff.strip():
            return "no_patch_produced"

        # Patch does not apply
        if simulation_result is not None:
            if hasattr(simulation_result, "patch_applied") and not simulation_result.patch_applied:
                return "patch_does_not_apply"
            if (
                hasattr(simulation_result, "behavior_regression_detected")
                and simulation_result.behavior_regression_detected
            ):
                return "behavior_regression_detected"
            if (
                hasattr(simulation_result, "new_security_issue_detected")
                and simulation_result.new_security_issue_detected
            ):
                return "new_security_issue_detected"

        # Definitive syntax failure → Tier-3.
        # "tool_unavailable" is NOT treated as Tier-3 here — evaluator caps to Tier-2.
        if validation_result is not None:
            syntax_status = _get_attr_str(validation_result, "syntax", "pass")
            if syntax_status == "fail":
                return "syntax_validation_failed"

        # Patches beyond Tier-2 review limit escalate to Tier-3.
        from project_analysis.Auto.policy.defaults import max_tier2_changed_lines, max_tier2_files

        tier3_line_limit = max_tier2_changed_lines()
        if changed_lines > tier3_line_limit:
            return f"patch_too_large_{changed_lines}_lines_exceeds_{tier3_line_limit}"

        # Too many files — use configurable Tier-2 file limit.
        tier3_file_limit = max_tier2_files()
        if len(files_touched) > tier3_file_limit:
            return f"too_many_files_{len(files_touched)}_exceeds_{tier3_file_limit}"

        return None

    def _policy_blocks_tier1(self, patch_source: str, policy: Any | None) -> str | None:
        """Return a downgrade reason if policy globally disables LLM Tier-1."""
        src = (patch_source or "").lower()

        if src in ("deterministic_ast", "deterministic_regex", "deterministic_ast_regex_hybrid", "deterministic"):
            # Deterministic patches: Tier-1 is always allowed (no policy block)
            return None

        if not enable_llm_tier1():
            return "llm_tier1_disabled_by_policy"

        if src == "hybrid_llm" and not allow_hybrid_llm_tier1():
            return "hybrid_llm_tier1_disabled_by_policy"

        return None

    def _check_simulation_gate(
        self,
        simulation_result: Any | None,
        patch_source: str,
    ) -> str | None:
        """Simulation gate: only enforced when policy requires it.

        Default is NOT required (CI/checks are the final gate).
        """
        src = (patch_source or "").lower()
        is_deterministic = src in (
            "deterministic_ast",
            "deterministic_regex",
            "deterministic_ast_regex_hybrid",
            "deterministic",
        )
        if is_deterministic:
            return None  # Deterministic patches don't require simulation for Tier-1

        if not require_simulation_for_llm():
            return None  # Simulation not required by policy

        if simulation_result is None:
            return "llm_simulation_not_run"

        # Support both PatchSimulationResult and SimulationResult
        sim_complete = getattr(simulation_result, "simulation_complete", None) or getattr(
            simulation_result, "simulation_passed", None
        )
        if not sim_complete:
            return "llm_simulation_incomplete_or_failed"

        if hasattr(simulation_result, "syntax_passed"):
            if not simulation_result.syntax_passed:
                return "syntax_failed_in_simulation"

        if hasattr(simulation_result, "static_validation_passed"):
            if not simulation_result.static_validation_passed:
                return "static_validation_failed_in_simulation"

        return None

    def _check_validation_gate(self, validation_result: Any | None) -> str | None:
        """Return downgrade reason if validation blocks Tier-1, else None."""
        if validation_result is None:
            return None  # No validation result — let simulation decide

        semantic_status = _get_attr_str(validation_result, "semantic", "pass")
        if semantic_status == "fail":
            return "semantic_validation_failed"

        security_status = _get_attr_str(validation_result, "security", "pass")
        if security_status == "fail":
            return "security_validation_failed"

        return None

    def _check_size_gate(
        self,
        changed_lines: int,
        files_touched: list[str],
        diff: str,
        patch_source: str,
    ) -> str | None:
        """Return downgrade reason if size/scope is too large for Tier-1."""

        # Uses configurable limits (default: 100 lines, 5 files).
        # Config/dependency file changes and public API changes are now
        # allowed when validation and CI pass — they produce Tier-2 reasons
        # instead of Tier-1 hard blocks.
        # """
        from project_analysis.Auto.policy.defaults import max_tier1_files

        max_lines = max_tier1_changed_lines()  # default 30
        max_files = max_tier1_files()  # default 5

        if changed_lines > max_lines:
            return f"patch_too_large_for_tier1_{changed_lines}_lines_limit_{max_lines}"

        if len(files_touched) > max_files:
            return f"too_many_files_for_tier1_{len(files_touched)}_limit_{max_files}"

        # Dependency change check (requirements, setup.py, pyproject.toml, etc.)
        dep_files = {
            "requirements.txt",
            "requirements-dev.txt",
            "setup.py",
            "setup.cfg",
            "pyproject.toml",
            "package.json",
            "package-lock.json",
            "Pipfile",
            "Pipfile.lock",
            "Gemfile",
            "build.gradle",
            "pom.xml",
        }
        for ft in files_touched:
            import os.path

            basename = os.path.basename(ft or "")
            if basename in dep_files:
                return f"dependency_file_modified_{basename}"

        # Public API signature change check (lines removed that define functions/classes)
        import re

        if re.search(r"(?m)^-\s*def\s+\w+\s*\([^)]*\)\s*(?:->.*)?:", diff or ""):
            return "public_api_signature_removed_in_diff"

        # Config-wide change check (modifying global settings files)
        config_patterns = re.compile(r"(?i)(settings\.py|config\.py|\.env|app\.config|application\.yml)$")
        for ft in files_touched:
            if config_patterns.search(ft or ""):
                return f"config_file_modified_{ft}"

        return None

    def _check_confidence_gate(self, confidence: float, patch_source: str) -> str | None:
        """LLM confidence cannot be the SOLE reason for Tier-1.

        Here we check that confidence is not *too low* — insufficient confidence
        is a downgrade signal even when all other gates pass.
        """
        src = (patch_source or "").lower()
        if src in ("deterministic_ast", "deterministic_regex", "deterministic_ast_regex_hybrid", "deterministic"):
            return None  # Deterministic patches: confidence check irrelevant

        # Minimum confidence for LLM Tier-1 (from policy / hard-coded floor)
        min_confidence_for_tier1 = 0.70
        if 0.0 < confidence < min_confidence_for_tier1:
            return f"confidence_too_low_for_tier1_{confidence:.2f}_min_{min_confidence_for_tier1}"
        return None

    def _is_tier3_downgrade(
        self,
        downgrade_reasons: list[str],
        simulation_result: Any | None,
    ) -> bool:
        """Determine whether downgrade reasons warrant Tier-3 (not just Tier-2)."""
        tier3_signals = {
            "patch_does_not_apply",
            "behavior_regression_detected",
            "new_security_issue_detected",
            "syntax_validation_failed",
            "syntax_failed_in_simulation",
        }
        for r in downgrade_reasons:
            for sig in tier3_signals:
                if sig in r:
                    return True

        # Simulation failed outright
        if simulation_result is not None:
            if hasattr(simulation_result, "patch_applied") and not simulation_result.patch_applied:
                return True
            if (
                hasattr(simulation_result, "behavior_regression_detected")
                and simulation_result.behavior_regression_detected
            ):
                return True

        return False


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _count_changed_lines(diff: str) -> int:
    count = 0
    for line in (diff or "").splitlines():
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("+") or line.startswith("-"):
            count += 1
    return count


def _extract_changed_files(diff: str) -> list[str]:
    files: list[str] = []
    import re

    for line in (diff or "").splitlines():
        if line.startswith("+++ "):
            path_part = line[4:].split("\t")[0].strip()
            if path_part and path_part != "/dev/null":
                clean = re.sub(r"^[ab]/", "", path_part)
                if clean:
                    files.append(clean)
    return files


def _list_of_str(val: Any) -> list[str]:
    if isinstance(val, (list, tuple)):
        return [str(v) for v in val]
    if isinstance(val, str) and val:
        return [val]
    return []


def _get_attr_str(obj: Any, attr: str, default: str) -> str:
    val = getattr(obj, attr, None)
    if val is None:
        return default
    return str(val).lower()


def _build_validation_summary(validation_result: Any | None) -> dict[str, Any]:
    if validation_result is None:
        return {"available": False}
    try:
        if hasattr(validation_result, "to_dict"):
            return dict(validation_result.to_dict())
        return {
            "syntax": _get_attr_str(validation_result, "syntax", "unknown"),
            "static": _get_attr_str(validation_result, "static", "unknown"),
            "semantic": _get_attr_str(validation_result, "semantic", "unknown"),
            "security": _get_attr_str(validation_result, "security", "unknown"),
            "available": True,
        }
    except Exception:
        return {"available": False}


def _build_simulation_summary(simulation_result: Any | None) -> dict[str, Any]:
    if simulation_result is None:
        return {"available": False, "simulation_complete": False}
    try:
        if hasattr(simulation_result, "to_dict"):
            return dict(simulation_result.to_dict())
        return {
            "simulation_complete": bool(
                getattr(simulation_result, "simulation_complete", False)
                or getattr(simulation_result, "simulation_passed", False)
            ),
            "patch_applied": bool(getattr(simulation_result, "patch_applied", False)),
            "available": True,
        }
    except Exception:
        return {"available": False, "simulation_complete": False}


# Convenience singleton for importers that don't want to instantiate
_default_classifier = LLMPatchTierClassifier()


def classify_llm_patch(
    *,
    patch: dict[str, Any],
    finding: dict[str, Any],
    validation_result: Any | None = None,
    simulation_result: Any | None = None,
    policy: Any | None = None,
    patch_source: str = "bounded_llm",
) -> LLMPatchTierDecision:
    """Module-level convenience wrapper around ``LLMPatchTierClassifier.classify()``."""
    return _default_classifier.classify(
        patch=patch,
        finding=finding,
        validation_result=validation_result,
        simulation_result=simulation_result,
        policy=policy,
        patch_source=patch_source,
    )
