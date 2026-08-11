"""AutoFix PR body metadata block — parse and identity verification."""

from __future__ import annotations

import re
from typing import Any

from project_analysis.Auto.branch_naming import compute_patch_hash, parse_autofix_branch
from project_analysis.Auto.diff_utils import _extract_diff_file_paths

_METADATA_BLOCK_RE = re.compile(
    r"<!--\s*autofix-metadata\s*\n(.*?)-->",
    re.DOTALL | re.IGNORECASE,
)
_KV_RE = re.compile(r"^([a-z_]+):\s*(.+)$", re.MULTILINE)


def build_autofix_metadata_block(
    *,
    job_id: str,
    finding_id: str,
    patch_hash: str,
    tier_candidate: str = "TIER_1",
    source: str = "autofix",
) -> str:
    """Return an HTML comment block embedded in PR bodies for idempotent reuse."""
    return (
        "<!-- autofix-metadata\n"
        f"job_id: {job_id}\n"
        f"finding_id: {finding_id}\n"
        f"patch_hash: {patch_hash}\n"
        f"tier_candidate: {tier_candidate}\n"
        f"source: {source}\n"
        "-->"
    )


def parse_autofix_metadata_from_body(body: str) -> dict[str, str]:
    """Extract AutoFix metadata key/value pairs from a PR body."""
    if not body:
        return {}
    match = _METADATA_BLOCK_RE.search(body)
    if not match:
        return {}
    block = match.group(1) or ""
    out: dict[str, str] = {}
    for m in _KV_RE.finditer(block):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def verify_existing_pr_identity(
    *,
    pr_body: str,
    pr_title: str,
    branch_name: str,
    expected_job_id: str,
    expected_finding_id: str,
    expected_patch_hash: str,
    expected_base_branch: str,
    expected_changed_files: list[str] | None = None,
    diff: str | None = None,
    pr_base_branch: str = "",
) -> tuple[bool, str, bool]:
    """Verify an existing open PR belongs to this AutoFix apply attempt.

    Returns ``(identity_verified, idempotency_reason, can_auto_merge_existing)``.
    """
    meta = parse_autofix_metadata_from_body(pr_body)
    parsed_branch = parse_autofix_branch(branch_name)

    if pr_base_branch and expected_base_branch and pr_base_branch != expected_base_branch:
        return False, "base_branch_mismatch", False

    if meta:
        job_ok = not expected_job_id or meta.get("job_id") == expected_job_id
        finding_ok = meta.get("finding_id") == expected_finding_id
        hash_ok = not expected_patch_hash or meta.get("patch_hash") == expected_patch_hash
        if job_ok and finding_ok and hash_ok:
            return True, "same_job_finding_patch", True
        return False, "patch_hash_or_finding_mismatch", False

    # Metadata missing — fall back to branch/title/file checks.
    if not parsed_branch.get("valid"):
        return False, "non_autofix_branch", False

    branch_finding = str(parsed_branch.get("finding_id") or "")
    branch_run = str(parsed_branch.get("run_id") or "")
    branch_hash = str(parsed_branch.get("patch_hash") or "")

    if branch_finding != expected_finding_id:
        return False, "finding_id_mismatch", False

    if expected_job_id and branch_run and branch_run != expected_job_id:
        return False, "job_id_mismatch", False

    if branch_hash:
        if branch_hash == expected_patch_hash:
            return True, "branch_patch_hash_match", True
        return False, "patch_hash_or_finding_mismatch", False

    # Legacy branch (no hash segment): same job+finding is reusable when title/body
    # indicate AutoFix and changed files align when available.
    title_lower = (pr_title or "").lower()
    body_lower = (pr_body or "").lower()
    autofix_marked = "autofix" in title_lower or "autofix" in body_lower or "cognitivtrust" in body_lower
    if not autofix_marked:
        return False, "legacy_pr_unverified", False

    if expected_job_id and branch_run == expected_job_id:
        file_ok = _changed_files_compatible(expected_changed_files, diff)
        if file_ok:
            return True, "legacy_branch_same_job_finding", True
        return False, "legacy_changed_files_mismatch", False

    if not expected_job_id and branch_finding == expected_finding_id:
        file_ok = _changed_files_compatible(expected_changed_files, diff)
        if file_ok:
            return True, "legacy_branch_same_finding", True

    return False, "legacy_pr_unverified", False


def _changed_files_compatible(expected_changed_files: list[str] | None, diff: str | None) -> bool:
    if not expected_changed_files and not diff:
        return True
    if diff:
        diff_files = sorted(_extract_diff_file_paths(diff))
        if expected_changed_files:
            expected = sorted({f.lstrip("/") for f in expected_changed_files})
            return diff_files == expected or set(expected).issubset(set(diff_files))
        return bool(diff_files)
    return bool(expected_changed_files)


def patch_hash_for_diff(diff: str) -> str:
    """Convenience wrapper used by apply paths."""
    return compute_patch_hash(diff)
