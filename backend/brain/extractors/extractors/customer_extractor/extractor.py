"""raw.customer → Customer / CustomerImpact / Commitment / BusinessMetric.

Skeleton extractor. Validates against ``raw.customer.json`` and
dispatches by ``kind``. Customer / ARR fields are *strictly* gated by
the PII allowlist — health_score, ARR, and tier are explicitly permitted
because compliance and release-readiness widgets need them.

See plan §3.4.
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

_log = structlog.get_logger("brain_extractors.customer")

_TOPIC = "raw.customer"

_KIND_TO_ATOM: dict[str, str] = {
    "customer_created": "customer",
    "customer_updated": "customer",
    "customer_churned": "customer",
    "customer_impact_recorded": "customer_impact",
    "commitment_created": "commitment",
    "commitment_updated": "commitment",
    "commitment_breached": "commitment",
    "business_metric_snapshot": "business_metric",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class CustomerExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.customer``."""

    name = "customer_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = (
        "name",
        "tier",
        "arr_usd",
        "segment",
        "region",
        "industry",
        "title",
        "summary",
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
            _log.info("customer_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        payload_in = dict(raw.get("payload") or {})
        source = raw.get("source") or payload_in.get("source") or "other"
        external_id = (
            raw.get("external_id")
            or payload_in.get("external_id")
            or payload_in.get("customer_id")
            or payload_in.get("name")
            or kind
        )
        atom_id = f"{atom_type}_{ctx.org_id}_{source}_{external_id}"

        atom = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"customer_extractor:{source}",
            "detection_method": "deterministic",
            "confidence": 0.95,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": raw.get("event_time") or _now_iso(),
            "evidence": str(payload_in.get("name") or payload_in.get("title") or kind)[:256],
            "payload": {**payload_in, "source": source},
        }
        return ExtractorResult(atoms=[atom])
