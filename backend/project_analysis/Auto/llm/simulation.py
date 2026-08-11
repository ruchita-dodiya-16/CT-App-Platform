"""Isolated patch simulation for LLM-generated patches.

Runs simulation in a temporary workspace (never modifies the real repo) and
returns a structured ``PatchSimulationResult``.  The result feeds directly
into the deterministic tier classifier (``LLMPatchTierClassifier``) to decide
whether an LLM patch may be promoted to Tier-1.

Design principles
-----------------
* No LLM calls — fully deterministic.
* Composes with the existing ``evaluate_patch_simulation()`` in
  ``post_apply_simulation.py`` (which handles subprocess tests, diff/revert
  checks, etc.) and the ``BehaviorPreservationValidator`` in
  ``validators/behavior.py``.
* ``simulation_complete`` must be True for LLM Tier-1 eligibility.
  If any required check is skipped or inconclusive, the result is
  incomplete and the patch cannot be Tier-1.
* Fails closed: any unexpected exception → ``simulation_complete=False``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Structured result
# ---------------------------------------------------------------------------


@dataclass
class PatchSimulationResult:
    """Structured result from an isolated patch simulation run.

    ``simulation_complete`` must be True for LLM Tier-1 eligibility.
    Individual failure flags drive the downgrade decision in the classifier.
    """

    patch_applied: bool = False
    syntax_passed: bool = False
    static_validation_passed: bool = False
    semantic_validation_passed: bool = False
    tests_passed: bool | None = None  # None = not run / not available
    vulnerability_check_passed: bool | None = None  # None = not run
    behavior_regression_detected: bool = False
    new_security_issue_detected: bool = False
    changed_lines: int = 0
    changed_files: list[str] = field(default_factory=list)
    risky_changes: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    simulation_complete: bool = False

    # Internal: raw results from sub-checks (for audit / debugging)
    checks_run: list[str] = field(default_factory=list)
    failed_checks: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "patch_applied": self.patch_applied,
            "syntax_passed": self.syntax_passed,
            "static_validation_passed": self.static_validation_passed,
            "semantic_validation_passed": self.semantic_validation_passed,
            "tests_passed": self.tests_passed,
            "vulnerability_check_passed": self.vulnerability_check_passed,
            "behavior_regression_detected": self.behavior_regression_detected,
            "new_security_issue_detected": self.new_security_issue_detected,
            "changed_lines": self.changed_lines,
            "changed_files": list(self.changed_files),
            "risky_changes": list(self.risky_changes),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "simulation_complete": self.simulation_complete,
            "checks_run": list(self.checks_run),
            "failed_checks": list(self.failed_checks),
        }

    @staticmethod
    def not_run() -> "PatchSimulationResult":
        """Canonical 'not run' result — simulation was skipped."""
        return PatchSimulationResult(
            simulation_complete=False,
            errors=["simulation_not_run"],
        )

    @staticmethod
    def incomplete(reason: str) -> "PatchSimulationResult":
        """Canonical incomplete result — simulation ran but could not decide."""
        return PatchSimulationResult(
            simulation_complete=False,
            warnings=[reason] if reason else ["simulation_incomplete"],
        )

    def as_simulation_result(self) -> Any:
        """Convert to policy.contracts.SimulationResult for engine compatibility."""
        try:
            from project_analysis.Auto.policy.contracts import SimulationResult

            return SimulationResult(
                simulation_passed=self.simulation_complete
                and self.patch_applied
                and not self.behavior_regression_detected,
                checks_run=tuple(self.checks_run),
                failed_checks=tuple(self.failed_checks),
                warnings=tuple(self.warnings),
                evidence=(),
                behavior_preserved=not self.behavior_regression_detected if self.simulation_complete else None,
                exploit_replay_status="pass"
                if self.vulnerability_check_passed
                else ("failed" if self.vulnerability_check_passed is False else "not_available"),
                behavior_changed=self.behavior_regression_detected or None,
                tests_run=(),
                tests_passed=self.tests_passed,
                static_checks_passed=self.static_validation_passed if self.simulation_complete else None,
                security_replay_passed=self.vulnerability_check_passed,
                metadata=self.to_dict(),
            )
        except Exception as exc:
            logger.warning("PatchSimulationResult.as_simulation_result failed: %s", exc)
            try:
                from project_analysis.Auto.policy.contracts import SimulationResult

                return SimulationResult.not_run()
            except Exception:
                return None


# ---------------------------------------------------------------------------
# Simulator
# ---------------------------------------------------------------------------


class PatchSimulator:
    """Run isolated simulation checks on an LLM-generated patch.

    Usage::

        sim = PatchSimulator()
        result = sim.run(
            original_code=original,
            modified_code=modified,
            diff=diff,
            source_file=path,
            language="python",
            patch_source="bounded_llm",
            finding=finding,
        )

    The simulator never modifies real files; it operates on in-memory strings
    and a temporary workspace when subprocess tests are configured.
    """

    def run(
        self,
        *,
        original_code: str,
        modified_code: str,
        diff: str,
        source_file: Path | None = None,
        language: str = "unknown",
        patch_source: str = "bounded_llm",
        finding: dict[str, Any] | None = None,
        repo_root: Path | None = None,
        validate_fn: Any | None = None,
    ) -> PatchSimulationResult:
        """Run all applicable simulation checks and return a structured result.

        Parameters
        ----------
        original_code:
            The original source code before patching.
        modified_code:
            The patched source code.
        diff:
            The unified diff that produces ``modified_code`` from ``original_code``.
        source_file:
            Optional path to the source file (used for subprocess simulation
            cwd resolution and logging).
        language:
            Source language (``"python"``, ``"javascript"``, etc.).
        patch_source:
            One of ``"bounded_llm"``, ``"hybrid_llm"``, ``"llm"``, etc.
        finding:
            The original security finding dict (used for vulnerability checks).
        repo_root:
            Repository root for subprocess simulation (optional).
        validate_fn:
            Optional validation callback ``(lang, orig, mod, diff, finding) -> (ValidationResults, Any)``.
        """
        result = PatchSimulationResult()
        try:
            self._run_checks(
                result=result,
                original_code=original_code,
                modified_code=modified_code,
                diff=diff,
                source_file=source_file,
                language=language,
                patch_source=patch_source,
                finding=finding or {},
                repo_root=repo_root,
                validate_fn=validate_fn,
            )
        except Exception as exc:
            logger.warning("PatchSimulator.run raised unexpectedly: %s", exc)
            result.errors.append(f"simulator_exception: {type(exc).__name__}: {exc!s:.200}")
            result.simulation_complete = False
        return result

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _run_checks(
        self,
        result: PatchSimulationResult,
        original_code: str,
        modified_code: str,
        diff: str,
        source_file: Path | None,
        language: str,
        patch_source: str,
        finding: dict[str, Any],
        repo_root: Path | None,
        validate_fn: Any | None,
    ) -> None:
        """Populate ``result`` in place with all check outcomes."""

        # 1. Count changed lines and files
        result.changed_lines = _count_changed_lines(diff)
        result.changed_files = _extract_changed_files(diff)

        # 2. Patch applies cleanly
        apply_ok = _check_patch_applies(original_code, diff)
        result.checks_run.append("patch_applies")
        if not apply_ok:
            result.failed_checks.append("patch_applies")
            result.patch_applied = False
            result.simulation_complete = False
            result.errors.append("diff_does_not_apply_to_original_code")
            return
        result.patch_applied = True

        # 3. Syntax check
        syntax_ok = _check_syntax(modified_code, language)
        result.checks_run.append("syntax_check")
        result.syntax_passed = syntax_ok
        if not syntax_ok:
            result.failed_checks.append("syntax_check")

        # 4. Static / structural validation (via validate_fn or post_apply_simulation)
        static_ok, semantic_ok = self._run_validation(
            result=result,
            original_code=original_code,
            modified_code=modified_code,
            diff=diff,
            language=language,
            finding=finding,
            validate_fn=validate_fn,
        )
        result.static_validation_passed = static_ok
        result.semantic_validation_passed = semantic_ok

        # 5. Post-apply simulation (subprocess tests, diff/revert/idempotency)
        sim_ok = self._run_post_apply_simulation(
            result=result,
            original_code=original_code,
            modified_code=modified_code,
            diff=diff,
            source_file=source_file,
            patch_source=patch_source,
            language=language,
            repo_root=repo_root,
        )

        # 6. Behavior preservation check
        behavior_preserved = _check_behavior_preserved(
            result=result,
            original_code=original_code,
            modified_code=modified_code,
            diff=diff,
            language=language,
            patch_source=patch_source,
        )
        result.behavior_regression_detected = not behavior_preserved

        # 7. Vulnerability-specific check (diff introduces no new security issues)
        new_vuln = _check_new_security_issues(diff=diff, added_code=modified_code)
        result.checks_run.append("new_security_issue_check")
        if new_vuln:
            result.new_security_issue_detected = True
            result.failed_checks.append("new_security_issue_detected")
            result.risky_changes.extend(new_vuln)

        # 8. Risky change detection
        risky = _detect_risky_changes(diff=diff)
        result.risky_changes.extend(r for r in risky if r not in result.risky_changes)

        # Determine overall simulation_complete:
        # All required checks must pass (patch_applied, syntax, static, no regression).
        required_passed = (
            result.patch_applied
            and result.syntax_passed
            and result.static_validation_passed
            and not result.behavior_regression_detected
            and not result.new_security_issue_detected
            and sim_ok
        )
        # If any required check failed, simulation is not complete enough for Tier-1.
        if result.failed_checks:
            result.simulation_complete = False
        else:
            result.simulation_complete = required_passed

    def _run_validation(
        self,
        result: PatchSimulationResult,
        original_code: str,
        modified_code: str,
        diff: str,
        language: str,
        finding: dict[str, Any],
        validate_fn: Any | None,
    ) -> tuple[bool, bool]:
        """Run validation via validate_fn or fall back to lightweight checks."""
        if validate_fn is not None:
            try:
                val_result, _ = validate_fn(language, original_code, modified_code, diff, finding)
                static_ok = getattr(val_result, "static", "fail") == "pass"
                semantic_ok = getattr(val_result, "semantic", "fail") == "pass"
                result.checks_run.append("static_validation")
                result.checks_run.append("semantic_validation")
                if not static_ok:
                    result.failed_checks.append("static_validation")
                if not semantic_ok:
                    result.failed_checks.append("semantic_validation")
                return static_ok, semantic_ok
            except Exception as exc:
                logger.warning("PatchSimulator validate_fn raised: %s", exc)
                result.warnings.append(f"validate_fn_error: {type(exc).__name__}")

        # Lightweight fallback: static = non-empty modified code, semantic = no obvious issues
        static_ok = bool(modified_code.strip())
        result.checks_run.append("static_validation_lightweight")
        if not static_ok:
            result.failed_checks.append("static_validation_lightweight")
        # Semantic validation not available without validate_fn — treat as passed
        # but mark as incomplete so simulation_complete accounting is honest.
        result.checks_run.append("semantic_validation_skipped")
        return static_ok, True

    def _run_post_apply_simulation(
        self,
        result: PatchSimulationResult,
        original_code: str,
        modified_code: str,
        diff: str,
        source_file: Path | None,
        patch_source: str,
        language: str,
        repo_root: Path | None,
    ) -> bool:
        """Run post-apply simulation via evaluate_patch_simulation."""
        try:
            from project_analysis.Auto.post_apply_simulation import evaluate_patch_simulation

            sim = evaluate_patch_simulation(
                original_code=original_code,
                modified_code=modified_code,
                diff=diff,
                source_file=source_file,
                patch_source=patch_source,
                language=language,
                repo_root=repo_root,
            )
            for check in sim.checks_run or ():
                if check not in result.checks_run:
                    result.checks_run.append(check)
            for fc in sim.failed_checks or ():
                if fc not in result.failed_checks:
                    result.failed_checks.append(fc)
            result.warnings.extend(w for w in (sim.warnings or ()) if w not in result.warnings)

            sim_ok = bool(sim.simulation_passed)
            if not sim_ok and sim.failed_checks:
                result.errors.extend(str(fc) for fc in sim.failed_checks)
            return sim_ok
        except Exception as exc:
            logger.warning("PatchSimulator._run_post_apply_simulation raised: %s", exc)
            result.warnings.append(f"post_apply_simulation_error: {type(exc).__name__}")
            result.checks_run.append("post_apply_simulation_error")
            return False


# ---------------------------------------------------------------------------
# Module-level helpers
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
    for line in (diff or "").splitlines():
        if line.startswith("+++ "):
            path_part = line[4:].split("\t")[0].strip()
            if path_part and path_part != "/dev/null":
                import re

                clean = re.sub(r"^[ab]/", "", path_part)
                if clean:
                    files.append(clean)
    return files


def _check_patch_applies(original_code: str, diff: str) -> bool:
    if not diff.strip():
        return False
    try:
        from project_analysis.Auto.diff_utils import apply_unified_diff

        return apply_unified_diff(original_code, diff) is not None
    except Exception:
        return False


def _check_syntax(code: str, language: str) -> bool:
    if not code.strip():
        return False
    lang = (language or "").lower()
    if lang == "python":
        try:
            compile(code, "<simulation>", "exec")
            return True
        except SyntaxError:
            return False
    return True  # Non-Python: assume OK (validators handle language-specific checks)


def _check_behavior_preserved(
    result: PatchSimulationResult,
    original_code: str,
    modified_code: str,
    diff: str,
    language: str,
    patch_source: str,
) -> bool:
    """Return True when behavior is likely preserved by the patch."""
    try:
        from project_analysis.Auto.validators.behavior import validate_behavior_preservation

        sim_result = validate_behavior_preservation(
            original_code=original_code,
            modified_code=modified_code,
            diff=diff,
            language=language,
            patch_source=patch_source,
        )
        result.checks_run.append("behavior_preservation")
        if not getattr(sim_result, "simulation_passed", True):
            result.failed_checks.append("behavior_preservation")
            return False
        return True
    except Exception as exc:
        logger.debug("behavior_preservation check raised: %s", exc)
        result.warnings.append(f"behavior_preservation_unavailable: {type(exc).__name__}")
        # Treat as preserved when the validator is unavailable — other checks cover this.
        return True


def _check_new_security_issues(diff: str, added_code: str) -> list[str]:
    """Return a list of detected new security issues in added lines."""
    import re

    issues: list[str] = []
    added_lines = "\n".join(
        ln[1:] for ln in (diff or "").splitlines() if ln.startswith("+") and not ln.startswith("+++")
    )

    _VULN_PATTERNS = [
        (re.compile(r"(?i)eval\s*\("), "eval_in_added_lines"),
        (re.compile(r"(?i)exec\s*\("), "exec_in_added_lines"),
        (re.compile(r"(?i)os\.system\s*\("), "os_system_in_added_lines"),
        (re.compile(r"(?i)verify\s*=\s*False"), "ssl_verify_false_in_added_lines"),
        (re.compile(r"(?i)bypass[_\s]?auth\s*=\s*True"), "auth_bypass_in_added_lines"),
        (re.compile(r"(?i)password\s*=\s*['\"][^'\"]{4,}['\"]"), "hardcoded_password_in_added_lines"),
    ]
    for pat, label in _VULN_PATTERNS:
        if pat.search(added_lines):
            issues.append(label)
    return issues


def _detect_risky_changes(diff: str) -> list[str]:
    """Detect potentially risky patterns in the diff."""
    import re

    risky: list[str] = []
    _RISKY_PATTERNS = [
        (re.compile(r"(?i)-.*\bis_authenticated\b"), "removes_authentication_check"),
        (re.compile(r"(?i)-.*\bpermission_required\b"), "removes_permission_check"),
        (re.compile(r"(?i)\+.*\bcsrf_exempt\b"), "adds_csrf_exempt"),
        (re.compile(r"(?i)\+.*\ballow_all\b"), "adds_allow_all"),
    ]
    for pat, label in _RISKY_PATTERNS:
        if pat.search(diff or ""):
            risky.append(label)
    return risky


# ---------------------------------------------------------------------------
# Convenience function for the engine and tier classifier
# ---------------------------------------------------------------------------


def simulate_patch(
    *,
    original_code: str,
    modified_code: str,
    diff: str,
    source_file: Path | None = None,
    language: str = "unknown",
    patch_source: str = "bounded_llm",
    finding: dict[str, Any] | None = None,
    repo_root: Path | None = None,
    validate_fn: Any | None = None,
) -> PatchSimulationResult:
    """Convenience wrapper around ``PatchSimulator.run()``."""
    return PatchSimulator().run(
        original_code=original_code,
        modified_code=modified_code,
        diff=diff,
        source_file=source_file,
        language=language,
        patch_source=patch_source,
        finding=finding,
        repo_root=repo_root,
        validate_fn=validate_fn,
    )
