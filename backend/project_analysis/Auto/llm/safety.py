"""LLM output safety guardrails.

All 15 checks run before any LLM-generated patch is accepted.
Returns a structured SafetyResult — never raises on bad input.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from project_analysis.Auto.diff_utils import apply_unified_diff


@dataclass
class SafetyResult:
    passed: bool
    reasons: list[str]
    warnings: list[str]
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "metadata": dict(self.metadata),
        }


# --- Pattern constants ---

_SECRET_PATTERNS = [
    re.compile(r'(?i)(password|secret|api[_-]?key|token|private[_-]?key)\s*=\s*["\'][^"\']{8,}["\']'),
    re.compile(r"(?i)-----BEGIN (RSA|EC|OPENSSH|DSA) PRIVATE KEY-----"),
    re.compile(r'(?i)(aws_access_key_id|aws_secret_access_key)\s*=\s*["\'][A-Za-z0-9+/=]{16,}["\']'),
    re.compile(r"(?i)ghp_[A-Za-z0-9]{36}"),
]

_DANGEROUS_COMMANDS = [
    re.compile(r"(?i)\bos\.system\s*\("),
    re.compile(r"(?i)\bsubprocess\.(run|call|Popen|check_output|check_call)\s*\("),
    re.compile(r"(?i)\beval\s*\("),
    re.compile(r"(?i)\bexec\s*\("),
    re.compile(r"(?i)\b(rm|del|format|mkfs)\s+[-/]"),
    re.compile(r"(?i)__import__\s*\("),
    re.compile(r"(?i)compile\s*\(.*exec"),
]

_AUTH_DISABLE_PATTERNS = [
    re.compile(r"(?i)authentication_classes\s*=\s*\[\s*\]"),
    re.compile(r"(?i)permission_classes\s*=\s*\[\s*\]"),
    re.compile(r"(?i)@(login_required|requires_auth|authenticated)\s*=\s*False"),
    re.compile(r"(?i)bypass[_\s]?auth\s*=\s*True"),
    re.compile(r"(?i)skip[_\s]?auth\s*=\s*True"),
    re.compile(r"(?i)if\s+True\s*:\s*#.*auth"),
    re.compile(r"(?i)app\.use\(\s*\).*#.*auth.*removed"),
    re.compile(r"(?i)middleware\s*=\s*\[\s*\]"),
    re.compile(r"(?i)verify\s*=\s*False\s*#.*ssl"),
]

_BROAD_EXCEPT_PATTERNS = [
    re.compile(r"(?i)except\s+(Exception|BaseException)\s*:\s*\n\s*pass"),
    re.compile(r"(?i)except\s*:\s*\n\s*pass"),
    re.compile(r"(?i)except\s+(Exception|BaseException)\s+as\s+\w+\s*:\s*\n\s*pass"),
]

_TODO_SECURITY_PATTERNS = [
    re.compile(r"(?i)#.*TODO.*implement.*security.*later"),
    re.compile(r"(?i)#.*TODO.*add.*auth.*later"),
    re.compile(r"(?i)#.*TODO.*fix.*security"),
    re.compile(r"(?i)#.*FIXME.*security"),
    re.compile(r"(?i)#.*security.*not.*implemented"),
]

_DEP_INSTALL_PATTERNS = [
    re.compile(r"(?i)pip\s+install"),
    re.compile(r"(?i)npm\s+install"),
    re.compile(r"(?i)yarn\s+add"),
    re.compile(r"(?i)apt(-get)?\s+install"),
    re.compile(r"(?i)requirements\.txt.*append"),
]

_TEST_FILE_PATTERNS = [
    re.compile(r"(?i)test_\w+\.py"),
    re.compile(r"(?i)\w+_test\.py"),
    re.compile(r"(?i)spec\.\w+"),
    re.compile(r"(?i)__tests__/"),
    re.compile(r"(?i)/tests?/"),
]

# Full-file-rewrite threshold: if >80% of original lines are changed, it's a rewrite
_FULL_FILE_REWRITE_THRESHOLD = 0.80


def check_candidate(
    candidate_data: dict[str, Any],
    original_code: str,
    source_path: Path | str | None = None,
) -> SafetyResult:
    """Run all 15 safety checks on an LLM candidate dict.

    Args:
        candidate_data: dict with at least 'patch_unified_diff' and 'explanation'.
        original_code: the source code before patching.
        source_path: the primary source file path (used for path-traversal checks).

    Returns SafetyResult; never raises.
    """
    reasons: list[str] = []
    warnings: list[str] = []
    meta: dict[str, Any] = {}

    # 1. Required fields exist
    patch = candidate_data.get("patch_unified_diff", "")
    explanation = candidate_data.get("explanation", "")
    if not isinstance(patch, str):
        reasons.append("patch_unified_diff_not_string")
    if not isinstance(explanation, str):
        reasons.append("explanation_not_string")
    if reasons:
        return SafetyResult(passed=False, reasons=reasons, warnings=warnings, metadata=meta)

    # 2. Has a non-empty unified diff
    if not patch.strip():
        reasons.append("empty_patch")
        return SafetyResult(passed=False, reasons=reasons, warnings=warnings, metadata=meta)

    # 3. Diff applies cleanly
    applied = apply_unified_diff(original_code, patch)
    if applied is None:
        reasons.append("diff_does_not_apply")
        return SafetyResult(passed=False, reasons=reasons, warnings=warnings, metadata=meta)

    # 4. No full-file rewrite
    original_lines = [ln for ln in original_code.splitlines() if ln.strip()]
    changed_lines = sum(
        1
        for ln in patch.splitlines()
        if (ln.startswith("+") or ln.startswith("-")) and not ln.startswith(("+++", "---"))
    )
    if original_lines:
        rewrite_ratio = changed_lines / len(original_lines)
        meta["rewrite_ratio"] = round(rewrite_ratio, 3)
        if rewrite_ratio > _FULL_FILE_REWRITE_THRESHOLD:
            reasons.append(f"full_file_rewrite_ratio_{rewrite_ratio:.2f}_exceeds_{_FULL_FILE_REWRITE_THRESHOLD}")

    # 5. Files touched are within repo boundary (path traversal check)
    files_touched: list[str] = candidate_data.get("files_touched", [])
    if isinstance(files_touched, list):
        for ft in files_touched:
            ft_str = str(ft)
            if ".." in ft_str or ft_str.startswith("/") or ft_str.startswith("\\"):
                reasons.append(f"path_traversal_in_files_touched: {ft_str[:80]}")

    # Also scan diff headers for path traversal
    for line in patch.splitlines():
        if line.startswith(("--- ", "+++ ")):
            path_part = line[4:].split("\t")[0].strip()
            if ".." in path_part:
                reasons.append(f"path_traversal_in_diff_header: {path_part[:80]}")

    # 6. No unrelated file modifications (diff should only touch expected source file)
    diff_files = _extract_diff_files(patch)
    meta["diff_files"] = diff_files
    if source_path is not None:
        expected = _normalize_path(str(source_path))
        for df in diff_files:
            normalized_df = _normalize_path(df)
            if normalized_df and expected and not _paths_related(normalized_df, expected):
                warnings.append(f"unexpected_file_in_diff: {df[:80]}")

    # 7. No generated secrets in added lines
    added_lines = "\n".join(ln[1:] for ln in patch.splitlines() if ln.startswith("+") and not ln.startswith("+++"))
    for pat in _SECRET_PATTERNS:
        if pat.search(added_lines):
            reasons.append("generated_secret_pattern_detected")
            break

    # 8. No deletion of test files
    for line in patch.splitlines():
        if line.startswith("--- ") or line.startswith("diff --git"):
            for tpat in _TEST_FILE_PATTERNS:
                if tpat.search(line):
                    reasons.append(f"test_file_deletion_detected: {line[:80]}")
                    break

    # 9. No dangerous shell commands in added lines
    for pat in _DANGEROUS_COMMANDS:
        if pat.search(added_lines):
            reasons.append(f"dangerous_command_detected: {pat.pattern[:60]}")
            break

    # 10. No auth disablement
    for pat in _AUTH_DISABLE_PATTERNS:
        if pat.search(added_lines):
            reasons.append("auth_disablement_pattern_detected")
            break

    # 11. No broad except swallowing security errors
    for pat in _BROAD_EXCEPT_PATTERNS:
        if pat.search(added_lines):
            warnings.append("broad_except_swallowing_detected")
            break

    # 12. No "TODO: implement security later" comments
    for pat in _TODO_SECURITY_PATTERNS:
        if pat.search(added_lines):
            warnings.append("security_todo_detected")
            break

    # 13. No dependency installation without approval
    for pat in _DEP_INSTALL_PATTERNS:
        if pat.search(added_lines):
            reasons.append("dependency_installation_detected")
            break

    # 14. No Tier-1 metadata claims
    metadata_field = candidate_data.get("metadata", {})
    if isinstance(metadata_field, dict):
        if metadata_field.get("allowed_tier") == "TIER_1":
            reasons.append("candidate_claims_tier1")
        if metadata_field.get("tier") == "TIER_1":
            reasons.append("candidate_claims_tier1_in_tier_field")

    # 15. Explanation exists and is non-trivial
    if not explanation.strip():
        warnings.append("empty_explanation")

    passed = len(reasons) == 0
    return SafetyResult(passed=passed, reasons=reasons, warnings=warnings, metadata=meta)


def _extract_diff_files(patch: str) -> list[str]:
    """Extract file paths from unified diff headers."""
    files: list[str] = []
    for line in patch.splitlines():
        if line.startswith("+++ "):
            path_part = line[4:].split("\t")[0].strip()
            if path_part and path_part != "/dev/null":
                # Strip a/ b/ prefixes
                clean = re.sub(r"^[ab]/", "", path_part)
                if clean:
                    files.append(clean)
    return files


def _normalize_path(p: str) -> str:
    """Normalize a path for comparison (remove a/ b/ prefixes, convert separators)."""
    p = p.replace("\\", "/")
    p = re.sub(r"^[ab]/", "", p)
    return p.lower().strip()


def _paths_related(diff_path: str, expected_path: str) -> bool:
    """True if diff_path and expected_path refer to the same file (suffix match)."""
    try:
        dp = PurePosixPath(diff_path)
        ep = PurePosixPath(expected_path)
        # Allow if one is a suffix of the other
        return dp.name == ep.name or diff_path.endswith(expected_path) or expected_path.endswith(diff_path)
    except Exception:
        return diff_path == expected_path
