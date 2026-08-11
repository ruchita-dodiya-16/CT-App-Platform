"""POST /feedback — emits a FeedbackAtom via the bus."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from brain_core.atoms.types import AtomType
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from ulid import ULID

from brain_api.dependencies.auth import JWTClaims, get_jwt_claims, require_access, require_org_access
from brain_api.governance.audit import audit_writer
from brain_api.governance.pii import get_redactor
from brain_api.metrics import ATOMS_EMITTED_TOTAL
from brain_api.redpanda_client import redpanda_producer

router = APIRouter(prefix="/feedback", tags=["feedback"])


class FeedbackBody(BaseModel):
    org_id: int = Field(..., ge=1)
    target_atom_id: str
    change_id: str | None = None
    surface: Literal["slack", "ide", "pr_review", "frontend", "api"] = "frontend"
    verdict: Literal[
        "true_positive",
        "false_positive",
        "useful",
        "not_useful",
        "approve",
        "reject",
        "thumbs_up",
        "thumbs_down",
    ]
    weight: float = Field(default=1.0, ge=0.0, le=10.0)
    comment: str | None = None


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def post_feedback(
    body: FeedbackBody,
    claims: Annotated[JWTClaims, Depends(get_jwt_claims)],
) -> dict[str, Any]:
    org_id = require_org_access(claims, body.org_id)
    require_access(claims, "governance", "analyze")
    redactor = get_redactor()
    redacted_comment, hits = redactor.redact_text(body.comment or "")
    feedback_id = str(ULID())

    payload = {
        "id": feedback_id,
        "org_id": org_id,
        "type": AtomType.FEEDBACK.value,
        "schema_version": "atom.v1",
        "source_system": f"feedback-{body.surface}",
        "detection_method": "human",
        "confidence": 1.0,
        "evidence": redacted_comment[:512] if redacted_comment else None,
        "change_id": body.change_id,
        "change_id_confidence": 1.0 if body.change_id else 0.0,
        "payload": {
            "target_atom_id": body.target_atom_id,
            "actor": claims.sub,
            "surface": body.surface,
            "verdict": body.verdict,
            "weight": body.weight,
            "comment": redacted_comment or None,
        },
    }

    producer = await redpanda_producer()
    await producer.emit(topic="atoms.feedback", payload=payload, key=org_id)
    ATOMS_EMITTED_TOTAL.labels(atom_type="feedback").inc()

    aw = await audit_writer()
    await aw.append(
        org_id=org_id,
        actor=claims.sub,
        surface="POST /v1/feedback",
        payload={"feedback_id": feedback_id, "verdict": body.verdict},
        request_id=claims.request_id,
        pii_redactions=hits,
    )
    return {"accepted": True, "feedback_id": feedback_id}
