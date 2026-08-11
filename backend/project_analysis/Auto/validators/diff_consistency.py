"""Ensure unified diff applied to original matches provided modified code."""

from __future__ import annotations

from project_analysis.Auto.diff_utils import verify_diff_matches_modified

__all__ = ["check_diff_consistency", "verify_diff_matches_modified"]


def check_diff_consistency(original_code: str, modified_code: str, diff: str) -> str:
    """Return 'pass' if diff applied to original equals modified; else 'fail'."""
    if verify_diff_matches_modified(original_code, modified_code, diff):
        return "pass"
    return "fail"
