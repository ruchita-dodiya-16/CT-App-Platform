"""Candidate normalization and stable ID generation.

Stable IDs are deterministic: same finding + patch + round always produces the
same ID, regardless of which gateway or model was used.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

from project_analysis.Auto.llm.contracts import LLMFixCandidate


def make_candidate_id(finding_id: str, patch: str, repair_round: int) -> str:
    """Deterministic candidate ID from finding ID, patch content, and repair round.

    Hash is stable: sha256(finding_id + ":" + normalized_patch + ":" + str(round))[:16].
    """
    normalized = _normalize_patch(patch)
    raw = f"{finding_id}:{normalized}:{repair_round}"
    return "cand_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def normalize_candidate(
    raw: dict[str, Any],
    finding_id: str,
    model: str | None,
    prompt_version: str,
    repair_round: int = 0,
) -> LLMFixCandidate | None:
    """Parse and normalize a raw LLM output dict into a typed LLMFixCandidate.

    Returns None if required fields are missing or the candidate is malformed.
    """
    if not isinstance(raw, dict):
        return None

    patch = raw.get("patch_unified_diff") or raw.get("diff") or ""
    if not isinstance(patch, str) or not patch.strip():
        return None

    explanation = str(raw.get("explanation", "")).strip()
    confidence_raw = raw.get("confidence", 0.0)
    try:
        confidence = float(confidence_raw)
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    files_touched = raw.get("files_touched", [])
    if not isinstance(files_touched, list):
        files_touched = []
    files_touched = [str(f) for f in files_touched if f]

    # Infer files_touched from diff headers if not provided
    if not files_touched:
        files_touched = _infer_files_from_diff(patch)

    risk_notes = raw.get("risk_notes", [])
    if not isinstance(risk_notes, list):
        risk_notes = []
    risk_notes = [str(r) for r in risk_notes if r]

    assumptions = raw.get("assumptions", [])
    if not isinstance(assumptions, list):
        assumptions = []
    assumptions = [str(a) for a in assumptions if a]

    candidate_id = make_candidate_id(finding_id, patch, repair_round)

    metadata: dict[str, Any] = {
        "generated_by": "llm",
        "allowed_tier": "TIER_2",
        "prompt_version": prompt_version,
        "repair_round": repair_round,
    }
    # Merge any extra metadata from raw
    raw_meta = raw.get("metadata", {})
    if isinstance(raw_meta, dict):
        for k, v in raw_meta.items():
            if k not in ("allowed_tier", "generated_by") and k not in metadata:
                metadata[k] = v

    return LLMFixCandidate(
        candidate_id=candidate_id,
        patch_unified_diff=patch,
        explanation=explanation,
        files_touched=files_touched,
        risk_notes=risk_notes,
        assumptions=assumptions,
        confidence=confidence,
        model=model,
        prompt_version=prompt_version,
        repair_round=repair_round,
        metadata=metadata,
    )


def enrich_with_safety(
    candidate: LLMFixCandidate,
    safety_passed: bool,
    safety_reasons: list[str],
    safety_warnings: list[str],
) -> None:
    """Mutate candidate metadata in place with safety check results."""
    candidate.metadata["safety_status"] = "pass" if safety_passed else "fail"
    if safety_reasons:
        candidate.metadata["safety_reasons"] = safety_reasons
    if safety_warnings:
        candidate.metadata["safety_warnings"] = safety_warnings


def enrich_with_validation(
    candidate: LLMFixCandidate,
    validation_passed: bool,
    validation_status_dict: dict[str, Any],
) -> None:
    """Mutate candidate metadata in place with validation results."""
    candidate.metadata["validation_status"] = "pass" if validation_passed else "fail"
    candidate.metadata["validation_detail"] = validation_status_dict


def _normalize_patch(patch: str) -> str:
    """Normalize diff for stable hashing: strip line endings and diff headers."""
    lines = []
    for ln in patch.splitlines():
        if ln.startswith(("---", "+++", "@@")):
            continue
        lines.append(ln.rstrip())
    return "\n".join(lines)


def _infer_files_from_diff(patch: str) -> list[str]:
    """Extract file names from diff +++ headers."""
    files = []
    for ln in patch.splitlines():
        if ln.startswith("+++ "):
            path_part = ln[4:].split("\t")[0].strip()
            if path_part and path_part != "/dev/null":
                clean = re.sub(r"^[ab]/", "", path_part)
                if clean:
                    files.append(clean)
    return files
