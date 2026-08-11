"""
Shared normalization logic for threat model findings.

Converts raw finding dicts from project analysis JSON artifacts into
typed dataclass instances, handling missing or malformed fields safely.
"""

from __future__ import annotations

import logging
from typing import Any

from phase3.schemas.baseline import BaselineFinding
from phase3.schemas.pr_analysis import PRFinding

logger = logging.getLogger(__name__)

_VALID_PR_STATUSES = frozenset({"introduced", "modified", "mitigated", "new"})


def normalize_baseline_finding(raw: dict[str, Any]) -> BaselineFinding | None:
    """Convert a raw finding dict into a ``BaselineFinding``.

    Returns ``None`` if the finding is missing critical fields.
    """
    title = _str(raw, "title")
    if not title:
        logger.debug("Skipping baseline finding with empty title")
        return None
    return BaselineFinding(
        title=title,
        threat_description=_str(raw, "threat_description"),
        categories=_str_list(raw, "categories"),
        archetype=_str(raw, "archetype"),
        severity=_normalize_severity(_str(raw, "severity")),
        confidence=_float(raw, "confidence"),
        locations=_dict_list(raw, "locations"),
        evidence=_str(raw, "evidence"),
        attack=_dict_field(raw, "attack"),
        exploit=_str(raw, "exploit"),
        impact=_str(raw, "impact"),
        fix=_str(raw, "fix"),
    )


def normalize_pr_finding(raw: dict[str, Any]) -> PRFinding | None:
    """Convert a raw PR finding dict into a ``PRFinding``.

    Returns ``None`` if the finding is missing critical fields.
    """
    title = _str(raw, "title")
    if not title:
        logger.debug("Skipping PR finding with empty title")
        return None

    pr_status = _str(raw, "pr_status").lower()
    if pr_status and pr_status not in _VALID_PR_STATUSES:
        logger.debug("Unknown pr_status '%s' for finding '%s'", pr_status, title)
        pr_status = ""

    return PRFinding(
        title=title,
        threat_description=_str(raw, "threat_description"),
        categories=_str_list(raw, "categories"),
        archetype=_str(raw, "archetype"),
        severity=_normalize_severity(_str(raw, "severity")),
        confidence=_float(raw, "confidence"),
        locations=_dict_list(raw, "locations"),
        evidence=_str(raw, "evidence"),
        attack=_dict_field(raw, "attack"),
        exploit=_str(raw, "exploit"),
        impact=_str(raw, "impact"),
        fix=_str(raw, "fix"),
        pr_status=pr_status,
    )


def normalize_metadata(raw: dict[str, Any]) -> tuple[str, list[dict[str, str]], int]:
    """Extract metadata fields from a threat model artifact.

    Returns ``(generated_at, repositories, total_findings)``.
    """
    meta = raw.get("metadata") or {}
    generated_at = str(meta.get("generated_at", ""))
    total_findings = int(meta.get("total_findings", 0))

    repositories: list[dict[str, str]] = []
    for repo in meta.get("repositories") or []:
        if isinstance(repo, dict):
            repositories.append(
                {
                    "name": str(repo.get("name", "")),
                    "commit": str(repo.get("commit", "")),
                }
            )

    return generated_at, repositories, total_findings


def _str(d: dict[str, Any], key: str) -> str:
    v = d.get(key)
    return str(v).strip() if v is not None else ""


def _float(d: dict[str, Any], key: str) -> float:
    v = d.get(key)
    if v is None:
        return 0.0
    try:
        return float(v)
    except (ValueError, TypeError):
        return 0.0


def _str_list(d: dict[str, Any], key: str) -> list[str]:
    v = d.get(key)
    if not isinstance(v, list):
        return []
    return [str(x).strip() for x in v if x is not None]


def _dict_list(d: dict[str, Any], key: str) -> list[dict[str, Any]]:
    v = d.get(key)
    if not isinstance(v, list):
        return []
    return [x for x in v if isinstance(x, dict)]


def _dict_field(d: dict[str, Any], key: str) -> dict[str, Any]:
    v = d.get(key)
    return v if isinstance(v, dict) else {}


def _normalize_severity(sev: str) -> str:
    s = sev.strip().lower()
    if s in ("critical", "high", "medium", "low"):
        return s
    return "medium"
