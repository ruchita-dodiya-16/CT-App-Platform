"""raw.infra → Service / DataStore / TrustBoundary / Capacity / FeatureFlag.

Skeleton extractor. Validates against ``raw.infra.json`` and dispatches
by ``kind``. The current implementation handles only the announcement
events; full lifecycle reconciliation (apply_succeeded → service_present)
is deferred to the dedicated infra plugins.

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

_log = structlog.get_logger("brain_extractors.infra")

_TOPIC = "raw.infra"

_KIND_TO_ATOM: dict[str, str] = {
    "service_provisioned": "service",
    "service_deprovisioned": "service",
    "data_store_provisioned": "data_store",
    "data_store_deprovisioned": "data_store",
    "trust_boundary_changed": "trust_boundary",
    "capacity_snapshot": "capacity",
    "feature_flag_changed": "feature_flag",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class InfraExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.infra``."""

    name = "infra_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = ("name", "key", "summary", "service", "cluster", "resource")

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
        if kind in ("infra_apply_succeeded", "infra_apply_failed"):
            # Apply events don't map 1:1 to a single atom — they fan out
            # to multiple service/data_store atoms via a follow-up pass.
            # For now we drop them so the schema is enforced but no
            # half-shaped atom is created. A future change moves this
            # into a dedicated reconciler that the Terraform plugin owns.
            _log.info("infra_extractor.apply_event_deferred", kind=kind)
            return ExtractorResult()

        atom_type = _KIND_TO_ATOM.get(kind)
        if not atom_type:
            _log.info("infra_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        payload_in = dict(raw.get("payload") or {})
        source = raw.get("source") or "terraform"
        external_id = (
            raw.get("external_id")
            or payload_in.get("name")
            or payload_in.get("key")
            or payload_in.get("service")
            or kind
        )
        atom_id = f"{atom_type}_{ctx.org_id}_{source}_{external_id}"

        is_deprovision = kind.endswith("_deprovisioned")
        atom: dict[str, Any] = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"infra_extractor:{source}",
            "detection_method": "deterministic",
            "confidence": 0.95,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": raw.get("event_time") or _now_iso(),
            "evidence": str(payload_in.get("name") or external_id)[:256],
            "payload": {**payload_in, "source": source},
        }
        if is_deprovision:
            atom["valid_to"] = atom["event_time"]
        return ExtractorResult(atoms=[atom])
