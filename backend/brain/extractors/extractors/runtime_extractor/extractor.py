"""raw.runtime → Incident / RuntimeError / Alert / Performance / SloBudget / OnCall / Runbook.

Skeleton extractor. Validates the envelope against ``raw.runtime.json``,
then dispatches by ``kind`` to a thin per-kind canonicaliser.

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

_log = structlog.get_logger("brain_extractors.runtime")

_TOPIC = "raw.runtime"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


_KIND_TO_ATOM: dict[str, str] = {
    "incident_triggered": "incident",
    "incident_acknowledged": "incident",
    "incident_resolved": "incident",
    "runtime_error": "runtime_error",
    "alert_triggered": "alert",
    "alert_resolved": "alert",
    "performance_snapshot": "performance",
    "slo_budget_snapshot": "slo_budget",
    "on_call_changed": "on_call",
    "runbook_updated": "runbook",
}


class RuntimeExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.runtime``."""

    name = "runtime_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = ("title", "summary", "service", "fingerprint", "runbook_url", "url")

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
            _log.info("runtime_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        payload_in = dict(raw.get("payload") or {})
        source = raw.get("source") or payload_in.get("source") or "other"
        event_time = raw.get("event_time") or _now_iso()
        # We pick an id seed that is stable across re-emits of the same
        # underlying event when the producer supplies one; otherwise we
        # fall back to a synthetic seed based on (org, source, kind, ts).
        external_id = (
            raw.get("external_id")
            or payload_in.get("external_id")
            or payload_in.get("fingerprint")
            or f"{source}_{kind}_{event_time}"
        )
        atom_id = f"{atom_type}_{ctx.org_id}_{source}_{external_id}"

        # Confidence is slightly lower than deterministic because runtime
        # envelopes vary widely and the skeleton mirrors fields straight
        # through without applying full normalisation yet.
        atom = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"runtime_extractor:{source}",
            "detection_method": "deterministic",
            "confidence": 0.85,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": event_time,
            "evidence": (payload_in.get("title") or kind)[:256],
            "payload": {**payload_in, "source": source},
        }
        return ExtractorResult(atoms=[atom])
