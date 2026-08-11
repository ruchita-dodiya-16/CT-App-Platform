"""
Threat model versioning service — CRUD for baselines and PR assessments.

Handles the lifecycle:
  initial_analysis → baseline_v1
  PR opened → analyzed against baseline_vN → pr_threat_assessment (status=pending)
  PR merged → merge assessment into baseline → baseline_v(N+1)
  PR closed → discard assessment
"""

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from sqlalchemy.exc import IntegrityError

from database.db import get_db_session
from database.models.threat_model_models import (
    PRThreatAssessment,
    ThreatModelBaseline,
)
from services.sca.project_analysis import merge_sca_persistence_payloads

logger = logging.getLogger(__name__)


class ThreatModelService:
    @staticmethod
    def create_initial_baseline(
        project_id: int,
        architecture_mermaid: str,
        threat_model: dict,
        sca_result: dict | None = None,
        created_by: str = "initial_analysis",
        base_branch: str = "",
    ) -> int:
        """Create a new versioned baseline. Returns the new version number.

        Uses SELECT FOR UPDATE to serialise concurrent version increments and
        retries up to 3 times on IntegrityError (e.g. unique constraint race).
        """
        # Normalise severity_label → severity before storage so the DB always
        # contains findings with a 'severity' field the frontend can read.
        from project_analysis.meta_orchestrator_agent import normalize_verified_findings_key

        threat_model = normalize_verified_findings_key(dict(threat_model))

        findings = threat_model.get("findings", [])
        for attempt in range(3):
            try:
                with get_db_session() as session:
                    existing = (
                        session.query(ThreatModelBaseline)
                        .filter(ThreatModelBaseline.project_id == project_id)
                        .order_by(ThreatModelBaseline.version.desc())
                        .with_for_update()
                        .first()
                    )
                    next_version = (existing.version + 1) if existing else 1

                    baseline = ThreatModelBaseline(
                        project_id=project_id,
                        version=next_version,
                        architecture_mermaid=architecture_mermaid,
                        threat_model_json=threat_model,
                        sca_result_json=sca_result,
                        finding_count=len(findings) if isinstance(findings, list) else 0,
                        created_by=created_by,
                        base_branch=(base_branch or "").strip() or None,
                    )
                    session.add(baseline)
                    session.flush()
                    logger.info(
                        "Created baseline v%d for project %d (%d findings)",
                        next_version,
                        project_id,
                        baseline.finding_count,
                    )
                    return next_version
            except IntegrityError:
                if attempt == 2:
                    raise
                logger.warning(
                    "IntegrityError creating baseline for project %d (attempt %d) — retrying",
                    project_id,
                    attempt + 1,
                )
        raise RuntimeError("create_initial_baseline: all retries exhausted")

    @staticmethod
    def get_current_baseline_version(project_id: int) -> Optional[int]:
        """Get the latest baseline version number, or None if no baseline."""
        with get_db_session() as session:
            row = (
                session.query(ThreatModelBaseline.version)
                .filter(ThreatModelBaseline.project_id == project_id)
                .order_by(ThreatModelBaseline.version.desc())
                .first()
            )
            return row[0] if row else None

    @staticmethod
    def get_current_baseline(project_id: int) -> Optional[ThreatModelBaseline]:
        """Get the latest baseline object."""
        with get_db_session() as session:
            return (
                session.query(ThreatModelBaseline)
                .filter(ThreatModelBaseline.project_id == project_id)
                .order_by(ThreatModelBaseline.version.desc())
                .first()
            )

    @staticmethod
    def baseline_exists(project_id: int) -> bool:
        with get_db_session() as session:
            return (
                session.query(ThreatModelBaseline.id).filter(ThreatModelBaseline.project_id == project_id).first()
            ) is not None

    @staticmethod
    def store_pr_assessment(
        project_id: int,
        pr_number: int,
        pr_url: str,
        repo_full_name: str,
        base_branch: str,
        baseline_version: int,
        pr_threat_model: Optional[dict] = None,
        sca_result: Optional[dict] = None,
        drift: Optional[dict] = None,
        recommendation: Optional[dict] = None,
        recommendation_action: str = "review",
        head_sha: Optional[str] = None,
    ) -> int:
        """Store PR analysis results linked to a baseline version. Returns assessment id.

        Uses SELECT FOR UPDATE to prevent duplicate pending assessments under concurrency.
        """
        with get_db_session() as session:
            existing_q = session.query(PRThreatAssessment).filter(
                PRThreatAssessment.project_id == project_id,
                PRThreatAssessment.pr_number == pr_number,
                PRThreatAssessment.status == "pending",
            )
            # Scope to the repo so a same-numbered PR in a sibling repo does not
            # overwrite this PR's pending assessment.
            if repo_full_name:
                existing_q = existing_q.filter(PRThreatAssessment.repo_full_name == repo_full_name)
            existing = existing_q.with_for_update().first()
            if existing:
                existing.baseline_version = baseline_version
                existing.base_branch = (base_branch or "").strip() or None
                # Preserve prior findings if the new result is empty — a re-analysis
                # that returns no findings (e.g. orchestrator failure) should not
                # erase valid findings stored by an earlier run.
                new_has_findings = bool(pr_threat_model and pr_threat_model.get("findings"))
                existing_has_findings = bool(
                    existing.pr_threat_model_json and existing.pr_threat_model_json.get("findings")
                    if isinstance(existing.pr_threat_model_json, dict)
                    else existing.pr_threat_model_json
                )
                if new_has_findings or not existing_has_findings:
                    existing.pr_threat_model_json = pr_threat_model
                else:
                    logger.info(
                        "store_pr_assessment: preserving existing findings for project %d PR #%d "
                        "(new result empty, existing has findings)",
                        project_id,
                        pr_number,
                    )
                existing.sca_result_json = sca_result
                existing.drift_json = drift
                existing.recommendation_json = recommendation
                existing.recommendation_action = recommendation_action
                if head_sha:
                    existing.head_sha = head_sha
                session.flush()
                logger.info(
                    "Updated PR assessment for project %d PR #%d (action=%s)",
                    project_id,
                    pr_number,
                    recommendation_action,
                )
                return existing.id

            assessment = PRThreatAssessment(
                project_id=project_id,
                pr_number=pr_number,
                pr_url=pr_url,
                repo_full_name=repo_full_name,
                base_branch=(base_branch or "").strip() or None,
                baseline_version=baseline_version,
                pr_threat_model_json=pr_threat_model,
                sca_result_json=sca_result,
                drift_json=drift,
                recommendation_json=recommendation,
                recommendation_action=recommendation_action,
                status="pending",
                head_sha=head_sha,
            )
            session.add(assessment)
            session.flush()
            logger.info(
                "Stored PR assessment for project %d PR #%d (action=%s)",
                project_id,
                pr_number,
                recommendation_action,
            )
            return assessment.id

    @staticmethod
    def merge_pr_into_baseline(
        project_id: int,
        pr_number: int,
        repo_full_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """On PR merge: check version conflict, create new baseline if valid.

        Both queries use SELECT FOR UPDATE to serialise concurrent merges and
        prevent two PRs from creating the same new_version simultaneously.
        """
        with get_db_session() as session:
            assessment_q = session.query(PRThreatAssessment).filter(
                PRThreatAssessment.project_id == project_id,
                PRThreatAssessment.pr_number == pr_number,
                PRThreatAssessment.status == "pending",
            )
            if repo_full_name:
                assessment_q = assessment_q.filter(PRThreatAssessment.repo_full_name == repo_full_name)
            assessment = assessment_q.with_for_update().first()
            if not assessment:
                return {"ok": False, "error": "No pending assessment found"}

            current = (
                session.query(ThreatModelBaseline)
                .filter(ThreatModelBaseline.project_id == project_id)
                .order_by(ThreatModelBaseline.version.desc())
                .with_for_update()
                .first()
            )
            current_version = current.version if current else 0

            if assessment.baseline_version != current_version:
                return {
                    "ok": False,
                    "error": (
                        f"Baseline changed (was v{assessment.baseline_version}, "
                        f"now v{current_version}). Re-analysis required."
                    ),
                }

            current_model = current.threat_model_json if current else {}
            pr_model = assessment.pr_threat_model_json or {}

            # If the orchestrator produced no findings, fall back to drift data so
            # that PRs which had a failed/empty orchestrator run still get their
            # newly-detected threats tagged and surfaced in the "Introduced by" filter.
            if not pr_model.get("findings"):
                drift = assessment.drift_json or {}
                fallback_findings = []
                for f in drift.get("added_findings") or []:
                    entry = dict(f)
                    entry.setdefault("pr_status", "new")
                    fallback_findings.append(entry)
                for f in drift.get("modified_findings") or []:
                    entry = dict(f)
                    entry.setdefault("pr_status", "modified")
                    fallback_findings.append(entry)
                if fallback_findings:
                    pr_model = {"findings": fallback_findings}
                    logger.info(
                        "merge_pr_into_baseline: pr_threat_model_json empty for project %d PR #%d "
                        "— falling back to %d drift findings",
                        project_id,
                        pr_number,
                        len(fallback_findings),
                    )

            new_version = current_version + 1
            merged = _merge_threat_models(
                current_model,
                pr_model,
                pr_number=pr_number,
                new_baseline_version=new_version,
            )

            new_baseline = ThreatModelBaseline(
                project_id=project_id,
                version=new_version,
                architecture_mermaid=current.architecture_mermaid if current else "",
                threat_model_json=merged,
                sca_result_json=merge_sca_persistence_payloads(
                    getattr(current, "sca_result_json", None),
                    getattr(assessment, "sca_result_json", None),
                ),
                finding_count=len(merged.get("findings", [])),
                created_by=f"pr_merge:PR#{pr_number}",
                base_branch=assessment.base_branch or (current.base_branch if current else None),
            )
            session.add(new_baseline)

            assessment.status = "merged"
            assessment.resolved_at = datetime.now(timezone.utc)

            logger.info(
                "Merged PR #%d into baseline v%d for project %d (%d findings)",
                pr_number,
                new_version,
                project_id,
                len(merged.get("findings", [])),
            )
            return {"ok": True, "new_version": new_version, "merged_findings": merged}

    @staticmethod
    def write_baseline_to_disk(project_id: int, threat_model_json: dict) -> None:
        """Write the merged baseline JSON to the project's analysis workspace.

        This ensures that the next PR analysis reads the updated baseline
        from disk rather than an outdated artifact from the previous scan.
        """
        try:
            import json

            from project_analysis.workspace import analysis_root

            output_dir = analysis_root(project_id)
            output_dir.mkdir(parents=True, exist_ok=True)
            artifact_path = output_dir / "validated_deduplicated_threat_model.json"
            artifact_path.write_text(
                json.dumps(threat_model_json, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            logger.info(
                "Wrote merged baseline artifact for project %d (%d findings) → %s",
                project_id,
                len(threat_model_json.get("findings", [])),
                artifact_path,
            )
        except Exception as exc:
            logger.warning(
                "write_baseline_to_disk failed for project %d: %s",
                project_id,
                exc,
            )

    @staticmethod
    def discard_pr_assessment(project_id: int, pr_number: int, repo_full_name: Optional[str] = None) -> None:
        """On PR close without merge: mark as discarded."""
        with get_db_session() as session:
            assessment_q = session.query(PRThreatAssessment).filter(
                PRThreatAssessment.project_id == project_id,
                PRThreatAssessment.pr_number == pr_number,
                PRThreatAssessment.status == "pending",
            )
            if repo_full_name:
                assessment_q = assessment_q.filter(PRThreatAssessment.repo_full_name == repo_full_name)
            assessment = assessment_q.first()
            if assessment:
                assessment.status = "discarded"
                assessment.resolved_at = datetime.now(timezone.utc)
                logger.info(
                    "Discarded PR assessment for project %d PR #%d",
                    project_id,
                    pr_number,
                )


def _merge_threat_models(baseline: dict, pr_model: dict, pr_number: int = 0, new_baseline_version: int = 0) -> dict:
    """Combine baseline findings with PR findings.

    New/modified findings from the PR are added (tagged with source_pr).
    Mitigated findings from the baseline are removed.
    Everything else carries forward unchanged.
    """
    baseline_findings = list((baseline or {}).get("findings", []))
    pr_findings = list((pr_model or {}).get("findings", []))

    baseline_by_title = {f.get("title", ""): f for f in baseline_findings if f.get("title")}

    for pf in pr_findings:
        status = str(pf.get("pr_status") or pf.get("status") or "").lower()
        title = pf.get("title", "")

        if status == "mitigated" and title in baseline_by_title:
            del baseline_by_title[title]
        elif status in ("new", "introduced", "modified"):
            existing = baseline_by_title.get(title)
            # If the finding already carries a source_pr from a prior PR merge,
            # preserve that attribution in all cases — even for "modified".
            # Only re-attribute if the finding has never been attributed to any PR.
            if existing and existing.get("source_pr") is not None:
                continue
            tagged = dict(pf)
            tagged["source"] = "pr_merge"
            if pr_number:
                tagged["source_pr"] = pr_number
            if new_baseline_version:
                tagged["introduced_in_baseline"] = new_baseline_version
            # Remove PR-only status fields so it looks like a normal baseline finding
            tagged.pop("pr_status", None)
            baseline_by_title[title] = tagged

    merged_findings = list(baseline_by_title.values())
    result = dict(baseline or {})
    result["findings"] = merged_findings
    if "metadata" in result and isinstance(result["metadata"], dict):
        result["metadata"]["total_findings"] = len(merged_findings)
    return result
