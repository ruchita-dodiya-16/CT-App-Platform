"""raw.scan → Threat / SecretLeak / License / Sbom / DataClassification / PolicyException.

Skeleton extractor. Validates against ``raw.scan.json`` and dispatches by
``kind`` to a per-kind canonicaliser. The detection_method is
``external_feed`` for vendor scanners; ``rule`` for policy_exception /
data_classification events (those come from internal governance writes).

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

_log = structlog.get_logger("brain_extractors.scan")

_TOPIC = "raw.scan"

_KIND_TO_ATOM: dict[str, str] = {
    "vulnerability_finding": "threat",
    "secret_leak_finding": "secret_leak",
    "license_finding": "license",
    "sbom_generated": "sbom",
    "data_classification_changed": "data_classification",
    "policy_exception_changed": "policy_exception",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ScanExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.scan``."""

    name = "scan_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = ("title", "summary", "path", "repo", "package_name", "spdx_id", "masked_value")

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
            _log.info("scan_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        payload_in = dict(raw.get("payload") or {})
        source = raw.get("source") or payload_in.get("source") or "other"
        repo = raw.get("repo") or payload_in.get("repo") or None
        external_id = (
            raw.get("external_id")
            or payload_in.get("fingerprint")
            or payload_in.get("name")
            or f"{source}_{kind}"
        )
        atom_id = f"{atom_type}_{ctx.org_id}_{source}_{external_id}"

        is_governance_kind = atom_type in {"data_classification", "policy_exception"}
        detection_method = "rule" if is_governance_kind else "external_feed"
        confidence = 0.95 if is_governance_kind else 0.85

        atom = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"scan_extractor:{source}",
            "detection_method": detection_method,
            "confidence": confidence,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": raw.get("event_time") or _now_iso(),
            "evidence": (payload_in.get("title") or payload_in.get("summary") or kind)[:256],
            "payload": {**payload_in, "repo": repo, "source": source},
        }
        return ExtractorResult(atoms=[atom])
