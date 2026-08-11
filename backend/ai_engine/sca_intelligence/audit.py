# SCA v2.5 - Spec §11.4 Audit helper
from __future__ import annotations

import logging

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from database.models.sca_ai import SCAAIInvocation

logger = logging.getLogger("sca_ai.audit")


def record_invocation(
    db: Session,
    *,
    org_id: int,
    run_id: str | None,
    agent: str,
    prompt_version: str,
    model_id: str,
    input_hash: str,
    output_hash: str,
    provenance: dict,
    cost_tokens: int,
    latency_ms: int,
    redaction_applied: bool,
    outcome: str,
) -> int:
    try:
        row = SCAAIInvocation(
            org_id=org_id,
            run_id=run_id,
            agent=agent,
            prompt_version=prompt_version,
            model_id=model_id,
            input_hash=input_hash,
            output_hash=output_hash,
            provenance=provenance,
            cost_tokens=cost_tokens,
            latency_ms=latency_ms,
            redaction_applied=redaction_applied,
            outcome=outcome,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return int(row.id)
    except SQLAlchemyError as exc:
        db.rollback()
        logger.warning(
            "sca_ai.audit_persist_failed org_id=%s agent=%s error_class=%s", org_id, agent, exc.__class__.__name__
        )
        return 0
