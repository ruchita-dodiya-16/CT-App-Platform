"""
Deterministic post-processing for Project Analysis findings.
"""

from __future__ import annotations

import hashlib
import re
from difflib import SequenceMatcher
from typing import Any, Dict, List

from project_analysis.constants import SEVERITY_SCORE_MAP


def normalize_severity_label(raw: str | None) -> str:
    if not raw:
        return "info"
    key = str(raw).strip().lower()
    aliases = {
        "informational": "info",
        "critical": "critical",
        "high": "high",
        "medium": "medium",
        "moderate": "medium",
        "low": "low",
        "info": "info",
    }
    return aliases.get(key, "info")


def severity_score(raw: str | None) -> int:
    return SEVERITY_SCORE_MAP.get(normalize_severity_label(raw), 1)


def normalize_file_path(path: str | None) -> str:
    if not path:
        return ""
    normalized = path.replace("\\", "/").strip()
    normalized = re.sub(r"/+", "/", normalized)
    return normalized.lower()


def canonical_finding_id(file_path: str | None, line: int | None, category: str | None) -> str:
    # Extract the repo name (first path segment) before lowercasing so that
    # multi-repo projects with different casing — e.g. auth-service vs AUTH-SERVICE —
    # produce distinct IDs and do not silently collide.
    raw_path = (file_path or "").replace("\\", "/").strip()
    repo_key = raw_path.split("/")[0] if raw_path else ""  # case-preserved
    file_key = normalize_file_path(file_path)  # full path lowercased
    line_key = int(line or 0)
    category_key = str(category or "").strip().lower()
    raw = f"{repo_key}:{file_key}:{line_key}:{category_key}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _title_hash(title: str | None) -> str:
    normalized = re.sub(r"\s+", " ", (title or "").strip().lower())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _semantic_text(finding: Dict[str, Any]) -> str:
    parts = [
        finding.get("title", ""),
        finding.get("description", ""),
        finding.get("exploit_scenario", ""),
        finding.get("recommendation", ""),
    ]
    txt = " ".join(str(p or "") for p in parts).strip().lower()
    txt = re.sub(r"\s+", " ", txt)
    return txt


def _semantic_duplicate(a: Dict[str, Any], b: Dict[str, Any], threshold: float) -> bool:
    # Deterministic string similarity with fixed threshold.
    a_txt = _semantic_text(a)
    b_txt = _semantic_text(b)
    if not a_txt or not b_txt:
        return False
    ratio = SequenceMatcher(None, a_txt, b_txt).ratio()
    return ratio >= threshold


def apply_deterministic_postprocess(
    findings: List[Dict[str, Any]],
    semantic_threshold: float = 0.92,
) -> Dict[str, Any]:
    normalized: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    seen_hash_keys: set[str] = set()

    for finding in findings:
        item = dict(finding)
        item["severity_label"] = normalize_severity_label(item.get("severity_label") or item.get("severity_raw"))
        item["severity_score"] = severity_score(item.get("severity_label"))
        item["file_path"] = normalize_file_path(item.get("file_path"))
        item["line"] = int(item.get("line") or 0)
        item["category"] = str(item.get("category") or "").strip().lower()
        item["canonical_id"] = canonical_finding_id(
            item.get("file_path"),
            item.get("line"),
            item.get("category"),
        )
        item["title_hash"] = _title_hash(item.get("title"))
        hash_key = f"{item['canonical_id']}:{item['title_hash']}"

        if hash_key in seen_hash_keys:
            dropped.append(
                {
                    "reason": "hash_duplicate",
                    "canonical_id": item["canonical_id"],
                    "title": item.get("title"),
                }
            )
            continue

        duplicate_by_semantic = False
        for existing in normalized:
            same_file = existing.get("file_path") == item.get("file_path")
            same_category = existing.get("category") == item.get("category")

            # Pass 1 — same category + same file (original behaviour, strict threshold).
            if same_category and same_file:
                if _semantic_duplicate(existing, item, semantic_threshold):
                    duplicate_by_semantic = True
                    dropped.append(
                        {
                            "reason": "semantic_duplicate",
                            "canonical_id": item["canonical_id"],
                            "title": item.get("title"),
                            "matched_with": existing.get("canonical_id"),
                        }
                    )
                    break

        if duplicate_by_semantic:
            continue

        seen_hash_keys.add(hash_key)
        normalized.append(item)

    normalized.sort(
        key=lambda f: (
            -int(f.get("severity_score") or 0),
            str(f.get("category") or ""),
            str(f.get("file_path") or ""),
            int(f.get("line") or 0),
            str(f.get("canonical_id") or ""),
        )
    )

    return {
        "findings": normalized,
        "dropped": dropped,
        "count": len(normalized),
        "semantic_threshold": semantic_threshold,
    }
