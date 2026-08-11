"""OutcomeLinker — stamps outcome fields on ProvenanceAtom records.

When a merge, incident, or close event arrives, this extractor:
1. Queries Neo4j for active (non-superseded) ProvenanceAtoms linked to the
   relevant change_id(s).
2. Creates a new superseded version of each ProvenanceAtom with the outcome
   fields filled in.
3. Links old → new via REPLACED_BY edge (standard bitemporal supersession).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import structlog

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)

_log = structlog.get_logger("brain_extractors.outcome_linker")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_provenance_id(old_id: str) -> str:
    """Derive a superseding provenance atom id from the original."""
    return f"{old_id}_out"


class OutcomeLinker(WebhookExtractor):
    name = "outcome_linker"
    consume_topics = ("atoms.merge", "atoms.incident", "atoms.change")

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        result = ExtractorResult()
        topic = raw.get("_topic") or ""
        kind = raw.get("kind") or raw.get("type") or ""

        if topic == "atoms.merge" or kind == "merge":
            await self._handle_merge(raw, ctx, result)
        elif topic == "atoms.incident" or kind == "incident":
            await self._handle_incident(raw, ctx, result)
        elif topic == "atoms.change" or kind == "change":
            await self._handle_change_close(raw, ctx, result)

        return result

    async def _handle_merge(
        self,
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        result: ExtractorResult,
    ) -> None:
        change_id = raw.get("change_id") or ctx.change_id
        if not change_id:
            _log.debug("outcome_linker.merge.no_change_id")
            return

        payload = raw.get("payload") or {}
        merge_sha = payload.get("merge_commit_sha") or raw.get("merge_commit_sha") or ""
        event_time = raw.get("event_time") or _now_iso()

        provenance_atoms = await self._find_active_provenance(ctx.org_id, change_id)
        for prov in provenance_atoms:
            self._supersede(
                prov,
                org_id=ctx.org_id,
                outcome="merged",
                outcome_ref=merge_sha,
                outcome_timestamp=event_time,
                result=result,
            )

    async def _handle_incident(
        self,
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        result: ExtractorResult,
    ) -> None:
        change_id = raw.get("change_id") or ctx.change_id
        incident_atom_id = raw.get("id") or ""
        event_time = raw.get("event_time") or _now_iso()

        change_ids: list[str] = []
        if change_id:
            change_ids.append(change_id)

        payload = raw.get("payload") or {}
        affected = payload.get("affected_services") or raw.get("affected_services") or []
        if affected and self._writer is not None:
            extra_ids = await self._find_changes_for_services(
                ctx.org_id, affected
            )
            change_ids.extend(cid for cid in extra_ids if cid not in change_ids)

        for cid in change_ids:
            provenance_atoms = await self._find_active_provenance(ctx.org_id, cid)
            for prov in provenance_atoms:
                self._supersede(
                    prov,
                    org_id=ctx.org_id,
                    outcome="incident",
                    outcome_ref=incident_atom_id,
                    outcome_timestamp=event_time,
                    result=result,
                )

    async def _handle_change_close(
        self,
        raw: Mapping[str, Any],
        ctx: ExtractorContext,
        result: ExtractorResult,
    ) -> None:
        payload = raw.get("payload") or {}
        status = payload.get("status") or raw.get("status")
        if status != "closed":
            return

        change_id = raw.get("change_id") or raw.get("id") or ctx.change_id
        if not change_id:
            return

        if self._writer is not None and await self._merge_exists(ctx.org_id, change_id):
            return

        event_time = raw.get("event_time") or _now_iso()
        provenance_atoms = await self._find_active_provenance(ctx.org_id, change_id)
        for prov in provenance_atoms:
            self._supersede(
                prov,
                org_id=ctx.org_id,
                outcome="superseded",
                outcome_ref=None,
                outcome_timestamp=event_time,
                result=result,
            )

    # ------------------------------------------------------------------
    # Neo4j helpers
    # ------------------------------------------------------------------

    async def _find_active_provenance(
        self, org_id: int, change_id: str
    ) -> list[dict[str, Any]]:
        if self._writer is None:
            return []
        cypher = """
            MATCH (p:ProvenanceAtom {org_id: $org_id, change_id: $change_id})
            WHERE p.superseded_by IS NULL
            RETURN p.id AS id, p.payload AS payload, p.event_time AS event_time,
                   p.change_id AS change_id
        """
        records: list[dict[str, Any]] = []
        async with self._writer.driver.session() as session:
            cursor = await session.run(
                cypher, {"org_id": org_id, "change_id": change_id}
            )
            async for record in cursor:
                payload_raw = record["payload"]
                if isinstance(payload_raw, str):
                    payload_raw = json.loads(payload_raw)
                records.append(
                    {
                        "id": record["id"],
                        "payload": payload_raw or {},
                        "event_time": str(record["event_time"] or ""),
                        "change_id": record["change_id"],
                    }
                )
        return records

    async def _find_changes_for_services(
        self, org_id: int, services: list[str]
    ) -> list[str]:
        if self._writer is None or not services:
            return []
        cypher = """
            MATCH (c:ChangeAtom {org_id: $org_id})
            WHERE c.superseded_by IS NULL
              AND any(s IN $services WHERE s IN
                  apoc.convert.fromJsonList(c.affected_services_json))
            RETURN c.id AS id
            LIMIT 50
        """
        ids: list[str] = []
        try:
            async with self._writer.driver.session() as session:
                cursor = await session.run(
                    cypher, {"org_id": org_id, "services": services}
                )
                async for record in cursor:
                    ids.append(record["id"])
        except Exception:
            _log.warning(
                "outcome_linker.service_lookup_failed",
                org_id=org_id,
                services=services,
                exc_info=True,
            )
        return ids

    async def _merge_exists(self, org_id: int, change_id: str) -> bool:
        if self._writer is None:
            return False
        cypher = """
            MATCH (m:MergeAtom {org_id: $org_id, change_id: $change_id})
            RETURN count(m) AS cnt
        """
        async with self._writer.driver.session() as session:
            cursor = await session.run(
                cypher, {"org_id": org_id, "change_id": change_id}
            )
            record = await cursor.single()
            return bool(record and record["cnt"] > 0)

    # ------------------------------------------------------------------
    # Supersession helper
    # ------------------------------------------------------------------

    def _supersede(
        self,
        old_prov: dict[str, Any],
        *,
        org_id: int,
        outcome: str,
        outcome_ref: str | None,
        outcome_timestamp: str,
        result: ExtractorResult,
    ) -> None:
        old_id = old_prov["id"]
        new_id = _new_provenance_id(old_id)
        now = _now_iso()

        old_payload = dict(old_prov.get("payload") or {})
        new_payload = {
            **old_payload,
            "outcome": outcome,
            "outcome_ref": outcome_ref,
            "outcome_timestamp": outcome_timestamp,
        }

        new_atom: dict[str, Any] = {
            "id": new_id,
            "org_id": org_id,
            "type": "provenance",
            "schema_version": "atom.v1",
            "source_system": "outcome_linker",
            "detection_method": "deterministic",
            "confidence": 1.0,
            "change_id": old_prov.get("change_id"),
            "change_id_confidence": 1.0,
            "event_time": outcome_timestamp,
            "ingest_time": now,
            "valid_from": now,
            "evidence": f"outcome={outcome} ref={outcome_ref}",
            "payload": new_payload,
        }
        result.atoms.append(new_atom)

        result.edges.append(
            {
                "src": old_id,
                "dst": new_id,
                "type": "REPLACED_BY",
                "properties": {"reason": f"outcome_{outcome}"},
            }
        )
