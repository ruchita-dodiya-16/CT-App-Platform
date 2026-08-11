"""raw.docs → Document / Rfc / Adr / Pattern / Antipattern / LibraryRecommendation.

Skeleton extractor. Validates against ``raw.docs.json`` and dispatches by
``kind`` to a per-kind canonicaliser. The PII gate is configured to keep
the document title / summary / body excerpt — the entire purpose of this
extractor is to surface those in IDE and PR-comment.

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

_log = structlog.get_logger("brain_extractors.docs")

_TOPIC = "raw.docs"

_KIND_TO_ATOM: dict[str, str] = {
    "document_created": "document",
    "document_updated": "document",
    "document_deleted": "document",
    "adr_created": "adr",
    "adr_accepted": "adr",
    "adr_superseded": "adr",
    "rfc_created": "rfc",
    "rfc_accepted": "rfc",
    "pattern_published": "pattern",
    "antipattern_published": "antipattern",
    "library_recommendation_published": "library_recommendation",
}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class DocsExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.docs``."""

    name = "docs_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = (
        "title",
        "summary",
        "url",
        "tags",
        "body_excerpt",
        "good_example",
        "bad_example",
        "linked_files_glob",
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
            _log.info("docs_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        payload_in = dict(raw.get("payload") or {})
        source = raw.get("source") or "other"
        external_id = (
            raw.get("external_id")
            or payload_in.get("adr_id")
            or payload_in.get("rfc_id")
            or payload_in.get("name")
            or payload_in.get("title")
            or kind
        )
        atom_id = f"{atom_type}_{ctx.org_id}_{source}_{external_id}"

        is_deletion = kind == "document_deleted"
        atom: dict[str, Any] = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"docs_extractor:{source}",
            "detection_method": "deterministic",
            "confidence": 0.95,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": raw.get("event_time") or _now_iso(),
            "evidence": str(payload_in.get("title") or external_id)[:256],
            "payload": {**payload_in, "source": source},
        }
        if is_deletion:
            # Supersession semantics: surface this as a valid_to closer rather
            # than a separate atom. The batch writer + change_correlator
            # combine to mark the prior version superseded.
            atom["valid_to"] = atom["event_time"]
        return ExtractorResult(atoms=[atom])
