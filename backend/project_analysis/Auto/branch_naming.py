"""AutoFix branch naming with stable patch hashes."""

from __future__ import annotations

import hashlib
import re
from typing import Any

_LEGACY_TIER1_RE = re.compile(
    r"^autofix/(?:(?P<run_id>[^/]+)/)?(?P<finding_id>[^/]+)$"
)
_HASH_TIER1_RE = re.compile(
    r"^autofix/(?:(?P<run_id>[^/]+)/)?(?P<finding_id>[^/]+)/(?P<patch_hash>[0-9a-f]{8})$"
)


def normalize_patch_for_hash(diff: str) -> str:
    """Normalize unified diff content for stable hashing."""
    lines: list[str] = []
    for line in (diff or "").splitlines():
        if line.startswith("\\"):
            continue
        if line.startswith(("--- ", "+++ ")):
            continue
        if line.startswith("@@"):
            lines.append(line.strip())
            continue
        if line.startswith(("+", "-")):
            lines.append(line[0] + line[1:].rstrip())
    return "\n".join(lines)


def compute_patch_hash(diff: str, *, length: int = 8) -> str:
    """Return a short stable hash for *diff* (default 8 hex chars)."""
    normalized = normalize_patch_for_hash(diff)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:length]


def build_tier1_branch_name(*, run_id: str | None, finding_id: str, diff: str) -> str:
    """Preferred Tier-1 branch: ``autofix/{run_id}/{finding_id}/{patch_hash}``."""
    patch_hash = compute_patch_hash(diff)
    if run_id:
        return f"autofix/{run_id}/{finding_id}/{patch_hash}"
    return f"autofix/{finding_id}/{patch_hash}"


def build_legacy_tier1_branch_name(*, run_id: str | None, finding_id: str) -> str:
    """Legacy Tier-1 branch without patch hash (backward compatible lookup)."""
    if run_id:
        return f"autofix/{run_id}/{finding_id}"
    return f"autofix/{finding_id}"


def build_collision_safe_branch_name(
    *,
    run_id: str | None,
    finding_id: str,
    diff: str,
    suffix: str = "v2",
) -> str:
    """Branch name when the primary hash branch collides with unrelated content."""
    base = build_tier1_branch_name(run_id=run_id, finding_id=finding_id, diff=diff)
    return f"{base}-{suffix}"


def parse_autofix_branch(branch: str) -> dict[str, Any]:
    """Parse an AutoFix branch name into structured fields."""
    branch = (branch or "").strip()
    if not branch.startswith("autofix/"):
        return {"valid": False, "format": "unknown"}

    m_hash = _HASH_TIER1_RE.match(branch)
    if m_hash:
        return {
            "valid": True,
            "format": "hash",
            "run_id": m_hash.group("run_id") or "",
            "finding_id": m_hash.group("finding_id") or "",
            "patch_hash": m_hash.group("patch_hash") or "",
        }

    m_legacy = _LEGACY_TIER1_RE.match(branch)
    if m_legacy:
        return {
            "valid": True,
            "format": "legacy",
            "run_id": m_legacy.group("run_id") or "",
            "finding_id": m_legacy.group("finding_id") or "",
            "patch_hash": "",
        }

    return {"valid": False, "format": "unknown", "raw": branch}
