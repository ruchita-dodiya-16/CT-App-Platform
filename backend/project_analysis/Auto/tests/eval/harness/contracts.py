"""Typed contracts for the AutoFix eval / regression harness.

All models are frozen dataclasses that serialise to plain dicts via
``.to_dict()`` so they can be saved as dashboard-ready JSON artifacts
without any extra serialisation dependency.

Design constraints
------------------
- No circular imports.  This module must import nothing from the Auto
  engine, codemods, or policy layer.
- Stable field names — treat these as a public artifact schema.
- No secrets or full source code stored in reports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# EvalCase  — definition of one entry in the golden corpus
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalCase:
    """Definition of one eval case in the golden corpus.

    ``repo_fixture_path`` points to the directory under
    ``fixtures/corpus/<case_id>/`` that contains the input source files.
    ``finding_fixture_path`` points to ``fixtures/findings/<case_id>.json``.

    The ``<PLACEHOLDER>`` token in the finding JSON's
    ``locations[0]["file"]`` is replaced at runtime with the actual path
    of the copied source file inside a temporary directory.
    """

    case_id: str
    name: str
    # Semantic category for grouping / threshold checks.
    # Examples: hardcoded_secret | missing_auth_guard | safe_noop |
    #           invalid_syntax   | multi_file
    category: str
    # Primary language: javascript | typescript | tsx | python | …
    language: str
    # Absolute path to the fixture corpus directory for this case.
    repo_fixture_path: Path
    # Absolute path to the finding JSON fixture.
    finding_fixture_path: Path

    # --- Expectations ---
    # Expected tier string ("TIER_1" / "TIER_2" / "TIER_3"), or None when
    # tier assertion is not meaningful for this case (e.g. invalid_syntax).
    expected_tier: str | None = None
    # Whether a non-empty patch is expected.
    expected_patch: bool = True
    # Whether the validator suite is expected to pass; None = don't assert.
    expected_validator_pass: bool | None = None
    # Substrings that must appear in at least one element of tier_reasons.
    expected_reason_contains: tuple[str, ...] = ()
    # Upper bound on the number of files touched by the patch.
    expected_files_touched_max: int = 1
    # Upper bound on changed lines (None = not asserted).
    expected_changed_lines_max: int | None = None
    # Whether LLM usage is allowed for this case (default: no).
    allow_llm: bool = False
    # Evidence profile name (resolved via fake_services.get_evidence_profile).
    evidence_profile: str = "stub"
    # Arbitrary case-level metadata for future extensions.
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "name": self.name,
            "category": self.category,
            "language": self.language,
            "repo_fixture_path": str(self.repo_fixture_path),
            "finding_fixture_path": str(self.finding_fixture_path),
            "expected_tier": self.expected_tier,
            "expected_patch": self.expected_patch,
            "expected_validator_pass": self.expected_validator_pass,
            "expected_reason_contains": list(self.expected_reason_contains),
            "expected_files_touched_max": self.expected_files_touched_max,
            "expected_changed_lines_max": self.expected_changed_lines_max,
            "allow_llm": self.allow_llm,
            "evidence_profile": self.evidence_profile,
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# EvalCaseResult  — outcome of running one case
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalCaseResult:
    """Per-case outcome produced by the eval runner.

    Status values
    -------------
    ``passed``  — result matched all expectations.
    ``failed``  — result did not match expectations (assertion failure).
    ``skipped`` — case was skipped (e.g. unsupported language).
    ``error``   — harness itself raised an unexpected exception.
    """

    case_id: str
    # passed | failed | skipped | error
    status: str
    category: str
    language: str

    # --- Patch / apply outcome ---
    patch_generated: bool = False
    # True when the diff was successfully applied to the temp file.
    patch_applied: bool = False

    # --- Validation ---
    validation_passed: bool = False

    # --- Tier / confidence ---
    tier: str | None = None
    confidence_score: float | None = None
    tier_reasons: tuple[str, ...] = ()
    validation_failures: tuple[str, ...] = ()

    # --- Diff size ---
    changed_files: int = 0
    changed_lines: int = 0

    # --- Syntax after patch ---
    # True / False when we could check; None when not applicable.
    syntax_valid_after_patch: bool | None = None

    # --- LLM ---
    llm_used: bool = False
    generated_by: str | None = None

    # --- Watchdog (placeholder — no watchdog component exists yet) ---
    watchdog_status: str | None = None

    # --- Timing ---
    duration_ms: int = 0

    # --- Errors from harness exceptions (not validation failures) ---
    errors: tuple[str, ...] = ()

    # --- Extra metadata for future extensions ---
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "status": self.status,
            "category": self.category,
            "language": self.language,
            "patch_generated": self.patch_generated,
            "patch_applied": self.patch_applied,
            "validation_passed": self.validation_passed,
            "tier": self.tier,
            "confidence_score": self.confidence_score,
            "tier_reasons": list(self.tier_reasons),
            "validation_failures": list(self.validation_failures),
            "changed_files": self.changed_files,
            "changed_lines": self.changed_lines,
            "syntax_valid_after_patch": self.syntax_valid_after_patch,
            "llm_used": self.llm_used,
            "generated_by": self.generated_by,
            "watchdog_status": self.watchdog_status,
            "duration_ms": self.duration_ms,
            "errors": list(self.errors),
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# EvalMetrics  — aggregate metrics across the full suite run
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalMetrics:
    """Dashboard-ready aggregate metrics for one eval suite run.

    All rate fields are floats in [0.0, 1.0].
    ``watchdog_revert_rate`` is ``None`` when the watchdog component is
    absent (currently always absent); set to 0.0 with a metadata note when
    the component is present but no reverts occurred.
    """

    total_cases: int = 0
    passed_cases: int = 0
    failed_cases: int = 0
    skipped_cases: int = 0
    error_cases: int = 0

    # Fraction of all non-skipped cases where a patch was generated.
    patch_generation_rate: float = 0.0
    # Fraction of patch-generated cases where apply also succeeded.
    patch_apply_success_rate: float = 0.0
    # Fraction of all non-skipped cases where validation passed.
    validation_pass_rate: float = 0.0
    # Fraction of patched cases where syntax was valid after patching.
    syntax_valid_rate: float = 0.0

    # Counts keyed by tier string ("TIER_1", "TIER_2", "TIER_3").
    tier_distribution: dict[str, int] = field(default_factory=dict)
    # Counts keyed by category string.
    category_distribution: dict[str, int] = field(default_factory=dict)
    # Counts keyed by failure reason string.
    failure_reason_counts: dict[str, int] = field(default_factory=dict)

    avg_changed_lines: float = 0.0
    p95_changed_lines: float = 0.0

    llm_usage_count: int = 0

    # None = not measured (no watchdog). 0.0 = measured, zero reverts.
    watchdog_revert_rate: float | None = None

    duration_ms_total: int = 0

    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_cases": self.total_cases,
            "passed_cases": self.passed_cases,
            "failed_cases": self.failed_cases,
            "skipped_cases": self.skipped_cases,
            "error_cases": self.error_cases,
            "patch_generation_rate": self.patch_generation_rate,
            "patch_apply_success_rate": self.patch_apply_success_rate,
            "validation_pass_rate": self.validation_pass_rate,
            "syntax_valid_rate": self.syntax_valid_rate,
            "tier_distribution": dict(self.tier_distribution),
            "category_distribution": dict(self.category_distribution),
            "failure_reason_counts": dict(self.failure_reason_counts),
            "avg_changed_lines": self.avg_changed_lines,
            "p95_changed_lines": self.p95_changed_lines,
            "llm_usage_count": self.llm_usage_count,
            "watchdog_revert_rate": self.watchdog_revert_rate,
            "duration_ms_total": self.duration_ms_total,
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# EvalReport  — top-level envelope written as a JSON artifact
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalReport:
    """Top-level eval report written as ``autofix_eval_report.json``.

    Safe to use as a dashboard artifact:
    - No full source code stored (only short excerpts at most).
    - No secrets stored.
    - git_sha is optional; harness does not require git.
    """

    version: str
    generated_at: datetime
    git_sha: str | None
    cases: tuple[EvalCaseResult, ...]
    metrics: EvalMetrics
    # Threshold values that were active during this run.
    thresholds: dict[str, Any]
    # Result of compare_to_baseline(); empty dict when no baseline loaded.
    baseline_comparison: dict[str, Any]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "generated_at": self.generated_at.isoformat(),
            "git_sha": self.git_sha,
            "cases": [c.to_dict() for c in self.cases],
            "metrics": self.metrics.to_dict(),
            "thresholds": dict(self.thresholds),
            "baseline_comparison": dict(self.baseline_comparison),
            "metadata": dict(self.metadata),
        }


# ---------------------------------------------------------------------------
# EvalRunConfig  — controls runner behaviour
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EvalRunConfig:
    """Configuration passed to ``run_eval_case`` / ``run_eval_suite``.

    All flags default to safe / offline / deterministic settings so the
    harness works in CI without any external services.
    """

    # Master LLM switch.  When False, ai_reasoner is disabled entirely.
    enable_llm: bool = False
    # When True, use FakeLLMGateway instead of the real LiteLLM gateway.
    use_fake_llm: bool = True
    # When False, the engine will still produce a diff but not write it to
    # disk (AUTOFIX_ENABLE_AUTO_APPLY_TIER1=0, AUTOFIX_DRY_RUN=1).
    enable_apply: bool = False
    # Placeholder: watchdog not yet implemented.
    enable_watchdog: bool = False
    # When True, inject AUTOFIX_REQUIRE_TEST_COVERAGE_FOR_TIER1=true into
    # the engine environment so Tier-1 requires has_tests evidence.
    require_test_coverage_for_tier1: bool | None = None
    # Evidence profile name resolved by fake_services.get_evidence_profile.
    evidence_profile: str = "stub"
    # Optional directory to write JSON/markdown reports; None = no output.
    output_dir: Path | None = None
    # Threshold overrides merged over the harness defaults.
    thresholds: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "enable_llm": self.enable_llm,
            "use_fake_llm": self.use_fake_llm,
            "enable_apply": self.enable_apply,
            "enable_watchdog": self.enable_watchdog,
            "require_test_coverage_for_tier1": self.require_test_coverage_for_tier1,
            "evidence_profile": self.evidence_profile,
            "output_dir": str(self.output_dir) if self.output_dir else None,
            "thresholds": dict(self.thresholds),
        }
