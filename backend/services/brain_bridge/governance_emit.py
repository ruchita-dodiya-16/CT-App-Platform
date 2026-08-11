"""Emit governance policy events to Brain (ingest → raw.governance → PolicyAtom)."""

from __future__ import annotations

import logging
from typing import Any

from services.brain_bridge.service import (
    brain_governance_enabled,
    build_governance_envelope,
    create_governance_outbox_entry,
    dispatch_governance_envelope,
)

logger = logging.getLogger(__name__)


def policy_to_brain_payload(policy: Any) -> dict[str, Any]:
    """Serialize a GovernancePolicy ORM row for the governance_extractor."""
    created = getattr(policy, "created_at", None)
    updated = getattr(policy, "updated_at", None)
    return {
        "policy_id": str(policy.id),
        "name": policy.name,
        "description": policy.description or "",
        "mode": policy.mode,
        "rules": list(policy.rules or []),
        "priority": int(policy.priority or 0),
        "is_active": bool(policy.is_active),
        "created_at": created.isoformat() if created else None,
        "updated_at": updated.isoformat() if updated else None,
    }


def emit_policy_to_brain(
    *,
    org_id: int,
    kind: str,
    policy: Any,
) -> None:
    """Send policy_create / policy_update to brain-api ingest (never raises)."""
    if not brain_governance_enabled():
        logger.debug("brain_governance_emit_skipped disabled org_id=%s kind=%s", org_id, kind)
        return
    try:
        raw = {"kind": kind, **policy_to_brain_payload(policy)}
        envelope = build_governance_envelope(org_id=org_id, kind=kind, raw_payload=raw)

        # Prefer durable outbox when the migration is applied; always try direct dispatch.
        try:
            from database.db import get_db_session

            with get_db_session() as session:
                outbox = create_governance_outbox_entry(
                    session,
                    org_id=org_id,
                    kind=kind,
                    raw_payload=raw,
                )
                if outbox is not None:
                    session.commit()
                    outbox_id = outbox.id
                    from tasks.brain_bridge_tasks import dispatch_brain_outbox_entry

                    dispatch_brain_outbox_entry.delay(outbox_id)
                    logger.info(
                        "brain_governance_outbox_enqueued org_id=%s kind=%s policy_id=%s outbox_id=%s",
                        org_id,
                        kind,
                        policy.id,
                        outbox_id,
                    )
        except Exception:
            logger.debug("brain_governance_outbox_unavailable", exc_info=True)

        result = dispatch_governance_envelope(envelope)
        if not result.get("ok"):
            logger.warning(
                "brain_governance_direct_dispatch_failed org_id=%s kind=%s policy_id=%s result=%s",
                org_id,
                kind,
                policy.id,
                result,
            )
    except Exception:
        logger.exception(
            "brain_governance_emit_failed org_id=%s kind=%s policy_id=%s",
            org_id,
            kind,
            getattr(policy, "id", "?"),
        )
