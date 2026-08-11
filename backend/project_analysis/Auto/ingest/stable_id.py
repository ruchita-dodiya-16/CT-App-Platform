"""Deterministic finding ID generation.

IDs are stable across repeated runs for the same finding — no random UUIDs,
no timestamps. Uses SHA-256 of canonical key fields.
"""

from __future__ import annotations

import hashlib


def generate_stable_id(
    *,
    source: str,
    rule_id: str = "",
    cve_id: str = "",
    osv_id: str = "",
    ghsa_id: str = "",
    file_path: str = "",
    line_start: int | None = None,
    package_name: str = "",
    package_version: str = "",
    repo: str = "",
    commit_sha: str = "",
) -> str:
    """Build a deterministic finding ID from stable key fields.

    For code findings (SAST): keyed by source + rule + file + line + repo.
    For dependency findings (SCA): keyed by source + vuln ID + package + repo.
    """
    vuln_key = rule_id or cve_id or osv_id or ghsa_id or ""

    parts = [
        source,
        vuln_key,
        file_path,
        str(line_start) if line_start is not None else "",
        package_name,
        package_version,
        repo,
        commit_sha,
    ]
    canonical = "\x00".join(parts)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
