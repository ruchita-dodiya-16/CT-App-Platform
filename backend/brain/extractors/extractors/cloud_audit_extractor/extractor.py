"""raw.cloud_audit → AccessGrant / JitAccess / PermissionRequest.

Skeleton extractor. Validates against ``raw.cloud_audit.json`` and
dispatches by ``kind``. These atoms drive the access-review dashboard
tile and the "suggested access" panel.

See plan §3.4 and §4.4 (Repo RBAC).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import structlog

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)
from extractors._framework.dlq import dlq_emit
from extractors._framework.envelope_validator import validate_envelope

_log = structlog.get_logger("brain_extractors.cloud_audit")

_TOPIC = "raw.cloud_audit"

_KIND_TO_ATOM: dict[str, str] = {
    "access_grant_created": "access_grant",
    "access_grant_revoked": "access_grant",
    "jit_access_elevated": "jit_access",
    "jit_access_expired": "jit_access",
    "permission_request_created": "permission_request",
    "permission_request_decided": "permission_request",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class CloudAuditExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.cloud_audit``."""

    name = "cloud_audit_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = (
        "principal",
        "principal_kind",
        "resource_kind",
        "resource_id",
        "reason",
        "justification",
    )

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        errs = validate_envelope(_TOPIC, raw)
        if errs:
            await dlq_emit(
                extractor=self.name,
                reason="schema_violation",
                raw=dict(raw),
                error="; ".join(errs[:5]),
            )
            return ExtractorResult()

        kind = raw.get("kind") or ""
        atom_type = _KIND_TO_ATOM.get(kind)
        if not atom_type:
            _log.info("cloud_audit_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        payload_in = dict(raw.get("payload") or {})
        source = raw.get("source") or "cloudtrail"
        principal = payload_in.get("principal") or "unknown"
        resource_kind = payload_in.get("resource_kind") or "other"
        resource_id = payload_in.get("resource_id") or "unknown"
        external_id = (
            raw.get("external_id")
            or f"{principal}:{resource_kind}:{resource_id}:{raw.get('event_time') or ''}"
        )
        atom_id = f"{atom_type}_{ctx.org_id}_{source}_{external_id}"

        atom = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"cloud_audit_extractor:{source}",
            "detection_method": "external_feed",
            "confidence": 0.95,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": raw.get("event_time") or _now_iso(),
            "evidence": f"{principal} {kind} {resource_kind}:{resource_id}"[:256],
            "payload": {**payload_in, "source": source},
        }
        return ExtractorResult(atoms=[atom])
