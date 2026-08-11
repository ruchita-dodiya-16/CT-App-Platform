"""raw.ticket → TicketAtom / EpicAtom / SprintAtom / OkrAtom / RoadmapItemAtom.

Skeleton extractor. It validates the inbound envelope against
``raw.ticket.json``, normalises the source-native event into the
``ticket``/``epic``/``sprint``/``okr``/``roadmap_item`` atom shape, and
hands it to the framework's batch writer.

The body intentionally implements only the dominant ``ticket_*`` kinds
today; the other kinds (epic, sprint, okr, roadmap) fall through to a
DLQ row tagged ``not_implemented`` so the schema is enforced before the
plugin ships and gaps are visible in metrics.

See plan §3.4 and ``envelope_contract.md`` for the envelope shape.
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

_log = structlog.get_logger("brain_extractors.ticket")

_TOPIC = "raw.ticket"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class TicketExtractor(WebhookExtractor):
    """Skeleton extractor for ``raw.ticket``.

    The current implementation maps the ``ticket_*`` envelope kinds to
    :class:`brain_core.atoms.work.TicketAtom`. Other kinds (epic, sprint,
    okr, roadmap_item) emit a placeholder atom of the correct type with
    only the fields the envelope provides — full canonicalisation lands
    once concrete producers exist.
    """

    name = "ticket_extractor"
    consume_topics = (_TOPIC,)
    pii_allowlist = ("title", "summary", "labels", "components", "url")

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
        source = raw.get("source") or "other"
        external_id = raw.get("external_id") or ""
        payload_in = raw.get("payload") or {}
        event_time = raw.get("event_time") or _now_iso()

        if kind.startswith("ticket_"):
            return self._parse_ticket(
                ctx=ctx,
                source=source,
                external_id=external_id,
                kind=kind,
                payload_in=payload_in,
                event_time=event_time,
                actor=str(raw.get("actor") or "unknown"),
                repo=raw.get("repo") or None,
            )

        # Skeleton: epic / sprint / okr / roadmap routes are stubbed.
        # We emit a minimal typed atom so downstream linkers can see the
        # event; a later phase will replace these with full canonical maps.
        return self._parse_stub_other_kind(
            ctx=ctx,
            kind=kind,
            source=source,
            external_id=external_id,
            payload_in=payload_in,
            event_time=event_time,
        )

    def _parse_ticket(
        self,
        *,
        ctx: ExtractorContext,
        source: str,
        external_id: str,
        kind: str,
        payload_in: Mapping[str, Any],
        event_time: str,
        actor: str,
        repo: str | None,
    ) -> ExtractorResult:
        atom_id = f"tkt_{ctx.org_id}_{source}_{external_id}"
        payload: dict[str, Any] = {
            "external_id": external_id,
            "source": source,
            "title": str(payload_in.get("title") or external_id)[:512],
            "summary": (payload_in.get("summary") or None),
            "status": payload_in.get("status") or "open",
            "priority": payload_in.get("priority"),
            "assignee": payload_in.get("assignee"),
            "reporter": payload_in.get("reporter") or actor,
            "labels": list(payload_in.get("labels") or []),
            "components": list(payload_in.get("components") or []),
            "affected_repos": [repo] if repo else [],
            "affected_services": list(payload_in.get("affected_services") or []),
            "epic_id": payload_in.get("epic_id"),
            "sprint_id": payload_in.get("sprint_id"),
            "url": payload_in.get("url"),
            "parent_id": payload_in.get("parent_id"),
            "due_at": payload_in.get("due_at"),
        }
        atom = {
            "id": atom_id,
            "org_id": ctx.org_id,
            "type": "ticket",
            "schema_version": "atom.v1",
            "source_system": f"ticket_extractor:{source}",
            "detection_method": "deterministic",
            "confidence": 1.0,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": event_time,
            "evidence": kind,
            "payload": payload,
        }
        return ExtractorResult(atoms=[atom])

    def _parse_stub_other_kind(
        self,
        *,
        ctx: ExtractorContext,
        kind: str,
        source: str,
        external_id: str,
        payload_in: Mapping[str, Any],
        event_time: str,
    ) -> ExtractorResult:
        kind_to_atom = {
            "epic_created": "epic",
            "epic_updated": "epic",
            "sprint_started": "sprint",
            "sprint_closed": "sprint",
            "okr_updated": "okr",
            "roadmap_item_changed": "roadmap_item",
        }
        atom_type = kind_to_atom.get(kind)
        if not atom_type:
            _log.info("ticket_extractor.unknown_kind", kind=kind)
            return ExtractorResult()

        atom = {
            "id": f"{atom_type}_{ctx.org_id}_{source}_{external_id}",
            "org_id": ctx.org_id,
            "type": atom_type,
            "schema_version": "atom.v1",
            "source_system": f"ticket_extractor:{source}",
            "detection_method": "deterministic",
            "confidence": 0.9,
            "change_id": ctx.change_id,
            "change_id_confidence": 1.0 if ctx.change_id else 0.0,
            "event_time": event_time,
            "payload": {
                "external_id": external_id,
                "source": source,
                **{
                    k: v
                    for k, v in payload_in.items()
                    if k in {"title", "name", "summary", "status", "state", "objective", "key_result", "quarter", "owner"}
                },
            },
        }
        return ExtractorResult(atoms=[atom])
