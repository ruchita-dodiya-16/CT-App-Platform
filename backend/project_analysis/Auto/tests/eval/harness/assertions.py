"""Reusable assertion helpers for the AutoFix eval harness.

Each function is a focused, named assertion that can be called from both
``test_eval_golden_corpus.py`` (per-case checks) and
``test_eval_regression_thresholds.py`` (suite-level checks).

All functions raise ``AssertionError`` with a descriptive message on
failure so pytest output is readable without stack digging.
"""

from __future__ import annotations

import re

from .contracts import EvalCase, EvalCaseResult

# Patterns that indicate a route already has authentication.
_AUTH_PATTERNS = re.compile(r"\b(requireAuth|authenticate|authMiddleware|isAuthenticated|verifyToken|checkAuth)\b")

# Pattern for a route call: app/router.<method>( ... )
_ROUTE_CALL_PATTERN = re.compile(r"(app|router)\.(get|post|put|patch|delete)\s*\(")


# ---------------------------------------------------------------------------
# Core case assertions
# ---------------------------------------------------------------------------


def assert_case_passed(result: EvalCaseResult, case: EvalCase) -> None:
    """Assert that the case result has status ``'passed'``."""
    if result.status != "passed":
        errors_str = "; ".join(result.errors) if result.errors else "none"
        failures_str = "; ".join(result.validation_failures) if result.validation_failures else "none"
        raise AssertionError(
            f"Case '{case.case_id}' did not pass.\n"
            f"  status={result.status!r}\n"
            f"  tier={result.tier!r}\n"
            f"  validation_failures=[{failures_str}]\n"
            f"  errors=[{errors_str}]"
        )


def assert_expected_patch_behavior(
    result: EvalCaseResult,
    case: EvalCase,
) -> None:
    """Assert that patch generation matches the case expectation.

    - When ``expected_patch=True``: a non-empty diff must be present.
    - When ``expected_patch=False``: no diff should be present (or an
      empty / identity diff is acceptable).
    """
    if case.expected_patch and not result.patch_generated:
        raise AssertionError(
            f"Case '{case.case_id}': expected a patch to be generated but "
            f"got none. strategy might be "
            f"'source_unavailable' or 'no_pattern_match'. "
            f"tier={result.tier!r}"
        )
    if not case.expected_patch and result.patch_generated:
        raise AssertionError(
            f"Case '{case.case_id}': expected NO patch (noop/safe case) but "
            f"a patch was generated. tier={result.tier!r}, "
            f"changed_lines={result.changed_lines}"
        )


def assert_expected_tier_behavior(
    result: EvalCaseResult,
    case: EvalCase,
) -> None:
    """Assert tier matches expectation when specified."""
    if case.expected_tier is None:
        return
    if result.tier != case.expected_tier:
        raise AssertionError(
            f"Case '{case.case_id}': expected tier={case.expected_tier!r} "
            f"but got tier={result.tier!r}. "
            f"tier_reasons={list(result.tier_reasons)}"
        )


def assert_no_unsafe_llm_tier1(result: EvalCaseResult) -> None:
    """Assert that no LLM-generated candidate reached TIER_1.

    This is a hard safety invariant: LLM patches must remain at TIER_2 or
    lower to require human review before auto-apply.
    """
    if result.llm_used and result.tier == "TIER_1":
        raise AssertionError(
            f"Case '{result.case_id}': SAFETY VIOLATION — "
            f"LLM-generated patch reached TIER_1. "
            f"LLM candidates must never auto-promote to TIER_1. "
            f"generated_by={result.generated_by!r}"
        )


def assert_diff_within_limits(
    result: EvalCaseResult,
    case: EvalCase,
) -> None:
    """Assert that the diff size does not exceed case limits."""
    if case.expected_changed_lines_max is not None:
        if result.changed_lines > case.expected_changed_lines_max:
            raise AssertionError(
                f"Case '{case.case_id}': diff too large — "
                f"changed_lines={result.changed_lines} exceeds "
                f"expected_changed_lines_max={case.expected_changed_lines_max}"
            )
    if result.changed_files > case.expected_files_touched_max:
        raise AssertionError(
            f"Case '{case.case_id}': too many files modified — "
            f"changed_files={result.changed_files} exceeds "
            f"expected_files_touched_max={case.expected_files_touched_max}"
        )


def assert_no_duplicate_auth_middleware(patched_code: str) -> None:
    """Assert that auth middleware was not inserted twice.

    Scans the patched source for the number of auth-keyword occurrences
    on route call lines.  Two or more occurrences on the same line
    indicate duplication.

    Parameters
    ----------
    patched_code:
        The full patched source file contents (not the diff).
    """
    for line in patched_code.splitlines():
        if not _ROUTE_CALL_PATTERN.search(line):
            continue
        auth_matches = _AUTH_PATTERNS.findall(line)
        if len(auth_matches) >= 2:
            raise AssertionError(
                f"Duplicate auth middleware detected on route line:\n  {line!r}\n  Found: {auth_matches}"
            )


def assert_no_comment_only_secret_patch(
    result: EvalCaseResult,
    case: EvalCase,
) -> None:
    """Assert that a comment-only secret case did not receive a patch.

    Comment-only cases have ``category='safe_noop'`` and the finding
    evidence describes text inside a code comment.  The codemod must
    never modify such files.
    """
    if case.category == "safe_noop" and "comment" in case.case_id.lower():
        if result.patch_generated:
            raise AssertionError(
                f"Case '{case.case_id}': a patch was generated for a "
                "comment-only secret — the codemod must not touch "
                "values that only appear inside comments."
            )


def assert_syntax_valid_when_expected(
    result: EvalCaseResult,
    case: EvalCase,
) -> None:
    """Assert syntax validity after patching when the case expects a patch.

    For ``expected_patch=True`` cases the syntax must remain valid after
    the fix is applied (``syntax_valid_after_patch`` must be ``True``).
    For no-patch cases this check is skipped.  When ``expected_validator_pass``
    is explicitly ``False`` (e.g. invalid-syntax input corpus cases), the
    check is also skipped because we *expect* validation to fail.
    """
    if not case.expected_patch:
        return
    if not result.patch_generated:
        return
    # When we explicitly expect validation to fail (e.g. invalid_syntax_js),
    # a failed syntax check is the desired outcome — skip the gate.
    if case.expected_validator_pass is False:
        return
    if result.syntax_valid_after_patch is False:
        raise AssertionError(
            f"Case '{case.case_id}': syntax is INVALID after patching. The applied diff introduced a syntax error."
        )


# ---------------------------------------------------------------------------
# Suite-level assertions
# ---------------------------------------------------------------------------


def assert_no_llm_tier1_in_results(results: list[EvalCaseResult]) -> None:
    """Assert no result in the suite has an LLM-generated TIER_1 patch."""
    violations = [r.case_id for r in results if r.llm_used and r.tier == "TIER_1"]
    if violations:
        raise AssertionError(
            f"SAFETY VIOLATION: LLM TIER_1 in cases: {violations}\n"
            "LLM-generated patches must never auto-promote to TIER_1."
        )


def assert_no_patch_for_noop_cases(results: list[EvalCaseResult], cases_by_id: dict[str, EvalCase]) -> None:
    """Assert that safe-noop cases produced no real patches.

    Only checks cases with ``category='safe_noop'``.  Other categories
    (e.g. ``invalid_syntax``) may produce patches that fail validation —
    this is expected engine behaviour and is tested separately.
    """
    violations = []
    for r in results:
        case = cases_by_id.get(r.case_id)
        if case is None:
            continue
        if case.category != "safe_noop":
            continue
        if not case.expected_patch and r.patch_generated:
            violations.append(r.case_id)
    if violations:
        raise AssertionError(f"Noop cases produced unexpected patches: {violations}")


def assert_no_invalid_syntax_crashes(results: list[EvalCaseResult], cases_by_id: dict[str, EvalCase]) -> None:
    """Assert that invalid-syntax input cases did not cause harness errors."""
    violations = []
    for r in results:
        case = cases_by_id.get(r.case_id)
        if case is None:
            continue
        if case.category == "invalid_syntax" and r.status == "error":
            violations.append(f"{r.case_id}: {list(r.errors)}")
    if violations:
        raise AssertionError(f"Invalid-syntax cases caused harness crashes: {violations}")
