"""
Baseline wrapper — loads existing project analysis artifacts into a normalized baseline.

Reads ``validated_deduplicated_threat_model.json`` and ``architecture.mmd``
from the project analysis workspace. Original files are never modified.
"""

from __future__ import annotations

import logging

from phase3.schemas.baseline import NormalizedBaseline
from phase3.utils.file_utils import (
    architecture_path,
    baseline_threat_model_path,
    load_json_artifact,
    load_text_artifact,
)
from phase3.utils.severity_utils import compute_severity_distribution
from phase3.wrappers.output_normalizer import (
    normalize_baseline_finding,
    normalize_metadata,
)

logger = logging.getLogger(__name__)


def _maybe_brain_baseline(project_id: int) -> dict | None:
    """Shadow-mode dual-run: ask Brain for the baseline. Returns dict or None."""
    try:
        import asyncio

        from services.brain_bridge import flags, request_phase3_baseline

        if not flags.phase3:
            return None
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                return None
        except RuntimeError:
            pass
        return asyncio.run(
            request_phase3_baseline(
                org_id=0,
                project_id=str(project_id),
                version="latest",
            )
        )
    except Exception:
        return None


def load_baseline(project_id: int) -> NormalizedBaseline:
    """Load the security baseline for an onboarded project.

    Returns a ``NormalizedBaseline`` even when artifacts are missing —
    the ``loaded`` flag and ``errors`` list indicate partial availability.
    """
    errors: list[str] = []

    brain_baseline = _maybe_brain_baseline(project_id)
    if brain_baseline:
        logger.info(
            "phase3.brain_baseline shadow-mode hit",
            extra={"project_id": project_id, "n": len(brain_baseline.get("findings") or [])},
        )

    threat_model_raw = load_json_artifact(baseline_threat_model_path(project_id))
    arch_mermaid = load_text_artifact(architecture_path(project_id))

    if threat_model_raw is None:
        errors.append(f"Baseline threat model not found for project_id={project_id}")
        return _empty_baseline(project_id, errors=errors)

    if not arch_mermaid:
        errors.append(f"Architecture diagram not found for project_id={project_id}")

    generated_at, repositories, total_findings = normalize_metadata(threat_model_raw)

    raw_findings = threat_model_raw.get("findings")
    if not isinstance(raw_findings, list):
        errors.append("Baseline threat model has no 'findings' array")
        raw_findings = []

    findings = []
    for i, raw in enumerate(raw_findings):
        if not isinstance(raw, dict):
            errors.append(f"Baseline finding[{i}] is not a dict, skipping")
            continue
        normalized = normalize_baseline_finding(raw)
        if normalized is not None:
            findings.append(normalized)

    severity_dist = compute_severity_distribution(findings)

    return NormalizedBaseline(
        project_id=project_id,
        generated_at=generated_at,
        repositories=repositories,
        findings=findings,
        architecture_mermaid=arch_mermaid,
        severity_distribution=severity_dist,
        total_findings=len(findings),
        loaded=True,
        errors=errors,
    )


def _empty_baseline(
    project_id: int,
    *,
    errors: list[str] | None = None,
) -> NormalizedBaseline:
    return NormalizedBaseline(
        project_id=project_id,
        generated_at="",
        repositories=[],
        findings=[],
        architecture_mermaid="",
        severity_distribution={"critical": 0, "high": 0, "medium": 0, "low": 0},
        total_findings=0,
        loaded=False,
        errors=errors or [],
    )
