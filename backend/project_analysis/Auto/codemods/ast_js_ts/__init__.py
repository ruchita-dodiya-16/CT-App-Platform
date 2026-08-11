"""Public wrapper functions for AST-aware JS/TS codemods.

Each function has the same signature as the legacy codemods:
    (file_path: str, finding: dict, context: dict) -> PatchResult

The wrapper tries AST-based transformation first. It falls back to the
legacy regex codemod when:
  - tree-sitter is not installed
  - the file cannot be parsed (too many errors)
  - the AST codemod produces no change (pattern not detected)
  - the post-patch safety check fails

The 'metadata' field in PatchResult includes:
  {"engine": "ast"} or {"engine": "regex_fallback", "fallback_reason": "..."}

Normalised integration metadata (always present):
  patch_source     : "ast_js_ts" | "legacy" | "no_patch"
  ast_attempted    : bool   — True when the AST transform ran (even if it failed)
  ast_safety_passed: bool   — True when AST safety checks passed
  fallback_used    : bool   — True when the legacy regex codemod was invoked

No LLM, no Context Graph, no network access.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..base import PatchResult, read_source, to_unified_diff
from ..js_ts_codemods import (
    apply_hardcoded_secret_js_ts_fix as _legacy_secret,
)
from ..js_ts_codemods import (
    apply_missing_auth_js_ts_fix as _legacy_auth,
)
from .hardcoded_secret import apply_ast_hardcoded_secret
from .missing_auth_guard import apply_ast_missing_auth_guard
from .parser import detect_language, parse_js_ts
from .safety import validate_patch

logger = logging.getLogger(__name__)

__all__ = [
    "ast_hardcoded_secret_js_ts_fix",
    "ast_missing_auth_js_ts_fix",
]


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _fallback(
    legacy_fn: Any,
    file_path: str,
    finding: dict[str, Any],
    context: dict[str, Any],
    reason: str,
    *,
    ast_attempted: bool = True,
    ast_safety_passed: bool = False,
) -> PatchResult:
    """Invoke legacy regex codemod and tag result with fallback metadata."""
    _integration = {
        "fallback_used": True,
        "ast_attempted": ast_attempted,
        "ast_safety_passed": ast_safety_passed,
    }
    try:
        result = legacy_fn(file_path, finding, context)
    except Exception as exc:
        logger.debug("legacy fallback raised: %s", exc)
        path = Path(file_path)
        original = ""
        try:
            original = read_source(path)
        except Exception:
            pass
        return PatchResult(
            original_code=original,
            modified_code=original,
            diff="",
            success=False,
            metadata={
                "engine": "regex_fallback",
                "fallback_reason": str(exc),
                "patch_source": "no_patch",
                **_integration,
            },
        )

    patch_source = "legacy" if result.success else "no_patch"
    meta = dict(result.metadata)
    meta.setdefault("engine", "regex_fallback")
    meta["fallback_reason"] = reason
    meta["patch_source"] = patch_source
    meta.update(_integration)
    return PatchResult(
        original_code=result.original_code,
        modified_code=result.modified_code,
        diff=result.diff,
        success=result.success,
        metadata=meta,
    )


def _make_noop(
    original: str,
    file_path: str,
    reason: str,
    *,
    ast_attempted: bool = False,
) -> PatchResult:
    return PatchResult(
        original_code=original,
        modified_code=original,
        diff="",
        success=False,
        metadata={
            "engine": "ast",
            "reason": reason,
            "patch_source": "no_patch",
            "ast_attempted": ast_attempted,
            "ast_safety_passed": False,
            "fallback_used": False,
        },
    )


# ---------------------------------------------------------------------------
# Hardcoded secret wrapper
# ---------------------------------------------------------------------------


def ast_hardcoded_secret_js_ts_fix(
    file_path: str,
    finding: dict[str, Any],
    context: dict[str, Any],
) -> PatchResult:
    """AST-aware hardcoded secret fix with regex fallback."""
    del context  # unused at this level; forwarded to legacy if needed

    path = Path(file_path)
    try:
        original = read_source(path)
    except OSError as exc:
        return _make_noop("", file_path, f"cannot read file: {exc}")

    language = detect_language(file_path)
    if language is None:
        return _fallback(
            _legacy_secret,
            file_path,
            finding,
            {"project_id": None},
            "unknown_extension",
            ast_attempted=False,
        )

    parse_result = parse_js_ts(original, language)
    if parse_result is None:
        return _fallback(
            _legacy_secret,
            file_path,
            finding,
            {"project_id": None},
            "tree_sitter_unavailable",
            ast_attempted=False,
        )

    if parse_result.has_errors:
        logger.debug("parse errors in %s, attempting AST codemod anyway", file_path)

    try:
        modified, changed = apply_ast_hardcoded_secret(original, language, finding, parse_result)
    except Exception as exc:
        logger.debug("AST hardcoded_secret raised: %s", exc)
        return _fallback(
            _legacy_secret,
            file_path,
            finding,
            {"project_id": None},
            f"ast_exception:{exc}",
            ast_attempted=True,
            ast_safety_passed=False,
        )

    if not changed:
        return _fallback(
            _legacy_secret,
            file_path,
            finding,
            {"project_id": None},
            "ast_no_match",
            ast_attempted=True,
            ast_safety_passed=False,
        )

    diff = to_unified_diff(original, modified, path.as_posix())

    safety = validate_patch(original, modified, diff, language, finding)
    if not safety.passed:
        logger.debug("safety check failed for %s: %s; falling back", file_path, safety.reason)
        return _fallback(
            _legacy_secret,
            file_path,
            finding,
            {"project_id": None},
            f"safety_failed:{safety.reason}",
            ast_attempted=True,
            ast_safety_passed=False,
        )

    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=diff,
        success=True,
        metadata={
            "engine": "ast",
            "language": language,
            "patch_source": "ast_js_ts",
            "ast_attempted": True,
            "ast_safety_passed": True,
            "fallback_used": False,
        },
    )


# ---------------------------------------------------------------------------
# Missing auth guard wrapper
# ---------------------------------------------------------------------------


def ast_missing_auth_js_ts_fix(
    file_path: str,
    finding: dict[str, Any],
    context: dict[str, Any],
) -> PatchResult:
    """AST-aware missing auth guard fix with regex fallback."""
    del context

    path = Path(file_path)
    try:
        original = read_source(path)
    except OSError as exc:
        return _make_noop("", file_path, f"cannot read file: {exc}")

    language = detect_language(file_path)
    if language is None:
        return _fallback(
            _legacy_auth,
            file_path,
            finding,
            {"project_id": None},
            "unknown_extension",
            ast_attempted=False,
        )

    parse_result = parse_js_ts(original, language)
    if parse_result is None:
        return _fallback(
            _legacy_auth,
            file_path,
            finding,
            {"project_id": None},
            "tree_sitter_unavailable",
            ast_attempted=False,
        )

    if parse_result.has_errors:
        logger.debug("parse errors in %s, attempting AST codemod anyway", file_path)

    try:
        modified, changed = apply_ast_missing_auth_guard(original, language, finding, parse_result)
    except Exception as exc:
        logger.debug("AST missing_auth_guard raised: %s", exc)
        return _fallback(
            _legacy_auth,
            file_path,
            finding,
            {"project_id": None},
            f"ast_exception:{exc}",
            ast_attempted=True,
            ast_safety_passed=False,
        )

    if not changed:
        return _fallback(
            _legacy_auth,
            file_path,
            finding,
            {"project_id": None},
            "ast_no_match",
            ast_attempted=True,
            ast_safety_passed=False,
        )

    diff = to_unified_diff(original, modified, path.as_posix())

    safety = validate_patch(original, modified, diff, language, finding)
    if not safety.passed:
        logger.debug("safety check failed for %s: %s; falling back", file_path, safety.reason)
        return _fallback(
            _legacy_auth,
            file_path,
            finding,
            {"project_id": None},
            f"safety_failed:{safety.reason}",
            ast_attempted=True,
            ast_safety_passed=False,
        )

    return PatchResult(
        original_code=original,
        modified_code=modified,
        diff=diff,
        success=True,
        metadata={
            "engine": "ast",
            "language": language,
            "patch_source": "ast_js_ts",
            "ast_attempted": True,
            "ast_safety_passed": True,
            "fallback_used": False,
        },
    )
