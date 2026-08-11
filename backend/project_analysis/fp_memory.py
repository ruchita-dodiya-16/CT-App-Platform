"""
False-positive memory for the project analysis pipeline.

Stores canonical_id and content fingerprints for findings that were dismissed
(either by the Verification Engine or by a user). On subsequent runs, known FPs
are filtered out *before* the Verification Engine sees them, preventing the same
noise from re-surfacing on every scan.

Fingerprinting strategy
-----------------------
We compute two complementary identifiers per finding:

1. canonical_id  — from ``deterministic_postprocess.canonical_finding_id()``.
   Encodes repo:file:line:category.  Precise but brittle to line-number drift.

2. fingerprint   — SHA-256 of ``(normalized_file_path, normalized_category,
   description_prefix_64_chars)``.  Survives minor refactors where the code
   moves a few lines because it ignores line numbers.

A finding is suppressed if *either* identifier matches a stored record for the
same project_id.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Fingerprint helpers
# ---------------------------------------------------------------------------


def _norm_str(s: str) -> str:
    return s.strip().lower()


def compute_fingerprint(file_path: str, category: str, description: str) -> str:
    """Stable content-based fingerprint for a finding.

    Intentionally ignores line numbers so the same logical issue is still
    recognized after minor code reformatting.
    """
    prefix = _norm_str(description)[:64]
    key = "|".join([_norm_str(file_path), _norm_str(category), prefix])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# Storage helpers (synchronous DB calls; run from sync context or executor)
# ---------------------------------------------------------------------------


def save_dismissed(
    project_id: int,
    canonical_id: str,
    fingerprint: str,
    reason: str = "verification_rejected",
    note: Optional[str] = None,
    dismissed_by: str = "system",
) -> None:
    """Persist a dismissed finding for future suppression.

    Idempotent: if the same canonical_id already exists for this project,
    the record is left unchanged.
    """
    from database.db import SessionLocal
    from database.models.threat_model_models import DismissedFinding

    session = SessionLocal()
    try:
        existing = (
            session.query(DismissedFinding)
            .filter(
                DismissedFinding.project_id == project_id,
                DismissedFinding.canonical_id == canonical_id,
            )
            .first()
        )
        if existing:
            return
        record = DismissedFinding(
            project_id=project_id,
            canonical_id=canonical_id,
            fingerprint=fingerprint,
            reason=reason,
            note=note,
            dismissed_at=datetime.now(timezone.utc),
            dismissed_by=str(dismissed_by),
        )
        session.add(record)
        session.commit()
        logger.debug(
            "Saved dismissed finding: project_id=%s canonical_id=%s reason=%s",
            project_id,
            canonical_id,
            reason,
        )
    except Exception as exc:
        session.rollback()
        logger.warning("Failed to save dismissed finding for project_id=%s: %s", project_id, exc)
    finally:
        session.close()


def load_dismissed(project_id: int) -> Dict[str, Set[str]]:
    """Load all dismissed finding identifiers for a project.

    Returns a dict with two sets:
        {
            "canonical_ids": {canonical_id, ...},
            "fingerprints":  {fingerprint, ...},
        }
    """
    from database.db import SessionLocal
    from database.models.threat_model_models import DismissedFinding

    session = SessionLocal()
    try:
        rows = (
            session.query(DismissedFinding.canonical_id, DismissedFinding.fingerprint)
            .filter(DismissedFinding.project_id == project_id)
            .all()
        )
        canonical_ids: Set[str] = set()
        fingerprints: Set[str] = set()
        for row in rows:
            if row.canonical_id:
                canonical_ids.add(row.canonical_id)
            if row.fingerprint:
                fingerprints.add(row.fingerprint)
        logger.debug(
            "Loaded %d dismissed findings for project_id=%s",
            len(canonical_ids),
            project_id,
        )
        return {"canonical_ids": canonical_ids, "fingerprints": fingerprints}
    except Exception as exc:
        logger.warning("Failed to load dismissed findings for project_id=%s: %s", project_id, exc)
        return {"canonical_ids": set(), "fingerprints": set()}
    finally:
        session.close()


def filter_known_fps(
    project_id: int,
    findings: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Remove findings whose canonical_id or fingerprint matches a stored dismissal.

    Args:
        project_id: The project being analyzed.
        findings: List of finding dicts from threat_model.json.

    Returns:
        Filtered list with known FPs removed.
    """
    from project_analysis.deterministic_postprocess import canonical_finding_id, normalize_file_path

    dismissed = load_dismissed(project_id)
    known_canonical = dismissed["canonical_ids"]
    known_fingerprints = dismissed["fingerprints"]

    if not known_canonical and not known_fingerprints:
        return findings

    kept: List[Dict[str, Any]] = []
    suppressed = 0
    for f in findings:
        fp = normalize_file_path(f.get("file_path") or "")
        line = int(f.get("line") or 0)
        cat = str(f.get("category") or "").strip().lower()
        desc = str(f.get("description") or f.get("threat_description") or "")

        cid = f.get("canonical_id") or canonical_finding_id(fp, line, cat)
        fprint = compute_fingerprint(fp, cat, desc)

        if cid in known_canonical or fprint in known_fingerprints:
            suppressed += 1
            logger.debug(
                "Suppressing known FP: canonical_id=%s fingerprint=%s file=%s",
                cid, fprint, fp,
            )
            continue
        kept.append(f)

    if suppressed:
        logger.info(
            "Suppressed %d known false-positive finding(s) for project_id=%s",
            suppressed,
            project_id,
        )
    return kept


# ---------------------------------------------------------------------------
# Pipeline integration helpers
# ---------------------------------------------------------------------------


def persist_verification_rejections(
    project_id: int,
    threat_model_pre_verification: Optional[Dict[str, Any]],
    validated_model: Optional[Dict[str, Any]],
) -> None:
    """After verification, store any findings that were dropped by the verifier.

    Compares the pre-verification finding set against the validated set.
    Any finding present before verification but absent after (i.e. rejected by
    the Verification Engine) is saved as a dismissed finding so future runs
    don't re-raise it.

    This is called from meta_orchestrator_agent.py after Stage 4 completes.
    """
    from project_analysis.deterministic_postprocess import canonical_finding_id, normalize_file_path

    if not threat_model_pre_verification or not validated_model:
        return

    pre_findings = threat_model_pre_verification.get("findings") or []
    post_findings = validated_model.get("findings") or validated_model.get("verified_findings") or []

    # Build the set of canonical IDs that survived verification
    post_canonical: Set[str] = set()
    for f in post_findings:
        fp = normalize_file_path(f.get("file_path") or "")
        line = int(f.get("line") or 0)
        cat = str(f.get("category") or "").strip().lower()
        post_canonical.add(f.get("canonical_id") or canonical_finding_id(fp, line, cat))

    rejected_count = 0
    for f in pre_findings:
        fp = normalize_file_path(f.get("file_path") or "")
        line = int(f.get("line") or 0)
        cat = str(f.get("category") or "").strip().lower()
        desc = str(f.get("description") or f.get("threat_description") or "")
        cid = f.get("canonical_id") or canonical_finding_id(fp, line, cat)

        if cid not in post_canonical:
            fprint = compute_fingerprint(fp, cat, desc)
            save_dismissed(
                project_id=project_id,
                canonical_id=cid,
                fingerprint=fprint,
                reason="verification_rejected",
                dismissed_by="system",
            )
            rejected_count += 1

    if rejected_count:
        logger.info(
            "Persisted %d verification-rejected finding(s) as dismissed FPs for project_id=%s",
            rejected_count,
            project_id,
        )
