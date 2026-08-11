"""
PR analysis wrapper — loads existing PR analysis artifacts into a normalized structure.

Reads ``pr_analysis_threat_model.json`` from the project analysis workspace
and categorizes findings by ``pr_status``. Original files are never modified.
"""

from __future__ import annotations

import logging

from phase3.schemas.pr_analysis import NormalizedPRAnalysis, PRFinding
from phase3.utils.file_utils import (
    load_json_artifact,
    pr_analysis_path,
)
from phase3.utils.severity_utils import compute_severity_distribution
from phase3.wrappers.output_normalizer import normalize_metadata, normalize_pr_finding

logger = logging.getLogger(__name__)


def load_pr_analysis(project_id: int, pr_number: int = 0) -> NormalizedPRAnalysis:
    """Load and normalize PR analysis results for a project.

    When ``pr_number`` is provided, loads the PR-specific artifact
    (``pr_analysis_threat_model_{pr_number}.json``) to prevent stale or
    cross-PR data from affecting the recommendation.  Falls back to the
    generic per-project filename if the PR-specific file does not exist.

    Returns a ``NormalizedPRAnalysis`` even when artifacts are missing —
    the ``loaded`` flag and ``errors`` list indicate partial availability.
    """
    errors: list[str] = []

    # Try PR-specific path first; fall back to the generic path.
    path = pr_analysis_path(project_id, pr_number)
    if pr_number and not path.exists():
        path = pr_analysis_path(project_id, 0)

    raw = load_json_artifact(path)
    if raw is None:
        errors.append(f"PR analysis artifact not found for project_id={project_id}")
        return _empty_pr_analysis(project_id, errors=errors)

    generated_at, repositories, total_findings = normalize_metadata(raw)

    raw_findings = raw.get("findings")
    if not isinstance(raw_findings, list):
        errors.append("PR analysis artifact has no 'findings' array")
        raw_findings = []

    findings: list[PRFinding] = []
    for i, item in enumerate(raw_findings):
        if not isinstance(item, dict):
            errors.append(f"PR finding[{i}] is not a dict, skipping")
            continue
        normalized = normalize_pr_finding(item)
        if normalized is not None:
            findings.append(normalized)

    introduced, modified, mitigated, new_findings = _categorize(findings)
    severity_dist = compute_severity_distribution(findings)

    return NormalizedPRAnalysis(
        project_id=project_id,
        generated_at=generated_at,
        repositories=repositories,
        findings=findings,
        introduced=introduced,
        modified=modified,
        mitigated=mitigated,
        new_findings=new_findings,
        severity_distribution=severity_dist,
        total_findings=len(findings),
        loaded=True,
        errors=errors,
    )


def _categorize(
    findings: list[PRFinding],
) -> tuple[list[PRFinding], list[PRFinding], list[PRFinding], list[PRFinding]]:
    """Split findings into introduced / modified / mitigated / new lists."""
    introduced: list[PRFinding] = []
    modified: list[PRFinding] = []
    mitigated: list[PRFinding] = []
    new_findings: list[PRFinding] = []

    for f in findings:
        status = f.pr_status
        if status == "introduced":
            introduced.append(f)
        elif status == "modified":
            modified.append(f)
        elif status == "mitigated":
            mitigated.append(f)
        elif status == "new":
            new_findings.append(f)
        else:
            new_findings.append(f)

    return introduced, modified, mitigated, new_findings


def _empty_pr_analysis(
    project_id: int,
    *,
    errors: list[str] | None = None,
) -> NormalizedPRAnalysis:
    return NormalizedPRAnalysis(
        project_id=project_id,
        generated_at="",
        repositories=[],
        findings=[],
        severity_distribution={"critical": 0, "high": 0, "medium": 0, "low": 0},
        total_findings=0,
        loaded=False,
        errors=errors or [],
    )
