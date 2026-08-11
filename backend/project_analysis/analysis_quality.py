"""
Analysis quality report for project analysis pipeline runs.

Inspects completed artifacts to determine whether a run succeeded cleanly,
completed in a degraded state (fallbacks used), or failed (no usable findings).

The quality report is written as ``analysis_run_metadata.json`` alongside the
other artifacts in ``analysis/<project_id>/``.  It is also returned in-process
so that task runners (``pr_analysis_tasks.py``) can update the run record's
``summary_json`` field without a DB migration.

Quality status levels:
  ``full``     — all three required artifacts present, no fallbacks, gates passed.
  ``degraded`` — fallback used in at least one stage, or quality gate warning,
                 but usable findings are present.
  ``failed``   — Stage 3 fallback produced 0 findings (empty threat model), or
                 architecture was placeholder AND threat model is also empty.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from project_analysis.workspace import analysis_root

logger = logging.getLogger(__name__)

# Marker written into architecture.mmd when Stage 2 produced a placeholder.
_ARCH_PLACEHOLDER_MARKER = "%% Auto-generated placeholder"
_ARCH_RECOVERED_MARKER = "%% Recovered from agent output"


@dataclass
class AnalysisQualityReport:
    """Portable quality summary for a completed project-analysis run."""

    quality_status: str  # "full" | "degraded" | "failed"
    fallback_used: bool
    fallback_stage: Optional[str]  # "2", "3", "4", or None
    fallback_reason: Optional[str]
    degraded_stages: list[str] = field(default_factory=list)
    degraded_reason: Optional[str] = None
    total_findings: int = 0
    verified_findings: int = 0
    architecture_is_placeholder: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "quality_status": self.quality_status,
            "fallback_used": self.fallback_used,
            "fallback_stage": self.fallback_stage,
            "fallback_reason": self.fallback_reason,
            "degraded_stages": self.degraded_stages,
            "degraded_reason": self.degraded_reason,
            "total_findings": self.total_findings,
            "verified_findings": self.verified_findings,
            "architecture_is_placeholder": self.architecture_is_placeholder,
        }


def _load_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def inspect_artifacts(
    project_id: int,
    org_id: Optional[int] = None,
) -> AnalysisQualityReport:
    """Inspect on-disk artifacts for a completed run and return a quality report.

    This function is read-only — it does not modify artifacts.
    """
    root = analysis_root(project_id, org_id=org_id)

    fallback_used = False
    fallback_stage: Optional[str] = None
    fallback_reason: Optional[str] = None
    degraded_stages: list[str] = []
    arch_is_placeholder = False
    total_findings = 0
    verified_count = 0

    # --- Architecture (Stage 2) ---
    arch_path = root / "architecture.mmd"
    if arch_path.is_file():
        try:
            arch_content = arch_path.read_text(encoding="utf-8")
            if _ARCH_PLACEHOLDER_MARKER in arch_content:
                arch_is_placeholder = True
                fallback_used = True
                fallback_stage = "2"
                fallback_reason = "Stage 2 produced a placeholder architecture diagram."
                degraded_stages.append("architecture")
        except OSError:
            pass
    else:
        arch_is_placeholder = True

    # --- Threat model (Stage 3) ---
    tm_path = root / "threat_model.json"
    tm_data = _load_json_safe(tm_path)
    tm_fallback = False
    if tm_data is None:
        tm_fallback = True
        fallback_used = True
        if fallback_stage is None:
            fallback_stage = "3"
            fallback_reason = "threat_model.json missing after Stage 3."
        degraded_stages.append("threat_modeler")
    else:
        meta = tm_data.get("metadata", {})
        if meta.get("fallback_used"):
            tm_fallback = True
            fallback_used = True
            if fallback_stage is None:
                fallback_stage = "3"
                fallback_reason = meta.get("fallback_reason", "Stage 3 fallback artifact.")
            degraded_stages.append("threat_modeler")
        total_findings = len(tm_data.get("findings", []))

    # --- Validated threat model (Stage 4) ---
    vtm_path = root / "validated_deduplicated_threat_model.json"
    vtm_data = _load_json_safe(vtm_path)
    if vtm_data is None:
        fallback_used = True
        if fallback_stage not in ("2", "3"):
            fallback_stage = "4"
            fallback_reason = "validated_deduplicated_threat_model.json missing after Stage 4."
        degraded_stages.append("verification")
    else:
        vtm_meta = vtm_data.get("metadata", {})
        if vtm_meta.get("fallback_used"):
            fallback_used = True
            if fallback_stage not in ("2", "3"):
                fallback_stage = "4"
                fallback_reason = vtm_meta.get(
                    "fallback_reason",
                    "Stage 4 fallback: findings promoted without independent verification.",
                )
            degraded_stages.append("verification")
        vf = vtm_data.get("verified_findings") or vtm_data.get("findings") or []
        verified_count = len(vf)

    # --- Determine quality_status ---
    if tm_fallback and total_findings == 0:
        # No threat model and no findings — nothing useful produced.
        quality_status = "failed"
        degraded_reason = "Stage 3 did not produce any findings. Threat model is empty."
    elif fallback_used:
        quality_status = "degraded"
        degraded_reason = fallback_reason
    else:
        quality_status = "full"
        degraded_reason = None

    # Deduplicate degraded_stages
    seen: set[str] = set()
    deduped: list[str] = []
    for s in degraded_stages:
        if s not in seen:
            seen.add(s)
            deduped.append(s)

    return AnalysisQualityReport(
        quality_status=quality_status,
        fallback_used=fallback_used,
        fallback_stage=fallback_stage,
        fallback_reason=fallback_reason,
        degraded_stages=deduped,
        degraded_reason=degraded_reason,
        total_findings=total_findings,
        verified_findings=verified_count,
        architecture_is_placeholder=arch_is_placeholder,
    )


def summarize_and_persist(
    project_id: int,
    org_id: Optional[int] = None,
    extra: Optional[dict[str, Any]] = None,
) -> AnalysisQualityReport:
    """Inspect artifacts, write ``analysis_run_metadata.json``, and return the report.

    ``extra`` may contain additional fields to merge into the metadata file
    (e.g. stage cost summary, VFS metrics).
    """
    report = inspect_artifacts(project_id, org_id=org_id)
    root = analysis_root(project_id, org_id=org_id)

    metadata: dict[str, Any] = {**report.to_dict()}
    if extra:
        metadata.update(extra)

    try:
        root.mkdir(parents=True, exist_ok=True)
        out_path = root / "analysis_run_metadata.json"
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2)
        logger.info(
            "analysis_run_metadata.json written for project_id=%s quality_status=%s fallback=%s",
            project_id,
            report.quality_status,
            report.fallback_used,
        )
    except OSError as exc:
        logger.warning("Could not write analysis_run_metadata.json for project_id=%s: %s", project_id, exc)

    return report
