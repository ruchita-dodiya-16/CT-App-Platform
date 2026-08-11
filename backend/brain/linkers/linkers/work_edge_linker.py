"""WorkEdgeLinker — semantic edges for ticket/work atoms."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from linkers._base import RealTimeLinker
from linkers.metrics import LINKER_EDGES
from linkers.neo4j_client import neo

_PROJECT_TOKEN_RE = re.compile(r"\b[A-Z][A-Z0-9]+(?:-[A-Z0-9]+){2,}\b")


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _payload(atom: Mapping[str, Any]) -> dict[str, Any]:
    raw = atom.get("payload") or {}
    if isinstance(raw, str):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return dict(raw) if isinstance(raw, Mapping) else {}


def _event_time(atom: Mapping[str, Any]) -> str:
    val = str(atom.get("event_time") or "").strip()
    return val if val and val != "None" else _now_iso()


def _correlation_refs(*values: Any) -> list[str]:
    refs: list[str] = []
    for value in values:
        text = str(value or "")
        refs.extend(match.group(0) for match in _PROJECT_TOKEN_RE.finditer(text))
    seen: set[str] = set()
    return [ref for ref in refs if not (ref in seen or seen.add(ref))]


class WorkEdgeLinker(RealTimeLinker):
    name = "work_edge_linker"
    consume_topics = ("atoms.ticket", "atoms.epic", "atoms.sprint")

    async def link(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        atype = str(atom.get("type") or "")
        if org_id <= 0:
            return
        if atype == "ticket":
            await self._link_ticket(atom, org_id)
        elif atype == "epic":
            await self._link_epic_ticket_refs(atom, org_id)
        elif atype == "sprint":
            await self._link_sprint_ticket_refs(atom, org_id)

    async def _link_ticket(self, atom: Mapping[str, Any], org_id: int) -> None:
        payload = _payload(atom)
        source = payload.get("source") or str(atom.get("source_system") or "ticket_extractor").split(":")[-1]
        external_id = str(payload.get("external_id") or "").strip()
        ticket_id = str(atom.get("id") or "")
        if not ticket_id:
            return

        refs = [external_id] if external_id else []
        refs.extend(_correlation_refs(payload.get("title"), payload.get("summary"), payload.get("url")))
        if refs:
            await self._link_change_by_ticket_ref(atom, org_id, ticket_id, refs)
        if payload.get("assignee"):
            await self._link_person(ticket_id, org_id, str(payload["assignee"]), atom)
        if payload.get("reporter"):
            await self._link_person(ticket_id, org_id, str(payload["reporter"]), atom, edge="REPORTED_BY")
        if payload.get("epic_id"):
            await self._link_work_parent(
                child_id=ticket_id,
                org_id=org_id,
                parent_type="epic",
                parent_external_id=str(payload["epic_id"]),
                source=str(source),
                edge="BELONGS_TO",
                atom=atom,
            )
        if payload.get("sprint_id"):
            await self._link_work_parent(
                child_id=ticket_id,
                org_id=org_id,
                parent_type="sprint",
                parent_external_id=str(payload["sprint_id"]),
                source=str(source),
                edge="SCOPED_TO",
                atom=atom,
            )
        components = [str(component).strip() for component in payload.get("components") or [] if str(component).strip()]
        for component in components:
            await self._link_work_scope(ticket_id, org_id, str(source), component, atom)

    async def _link_change_by_ticket_ref(
        self,
        atom: Mapping[str, Any],
        org_id: int,
        ticket_id: str,
        refs: list[str],
    ) -> None:
        n = await neo.write(
            """
            MATCH (t:Atom {id: $ticket_id, org_id: $org_id, type: 'ticket'})
            MATCH (c:Atom {org_id: $org_id, type: 'change'})
            WITH t, c, [ref IN $refs WHERE ref <> ''] AS refs,
                 toLower(coalesce(c.id, '') + ' ' + coalesce(c.change_id, '') + ' ' + coalesce(c.payload, '')) AS haystack
            WHERE any(ref IN refs WHERE haystack CONTAINS toLower(ref))
            MERGE (c)-[r:IMPLEMENTS {org_id: $org_id}]->(t)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.82,
                          r.detection_method = 'ticket_reference_match',
                          r.evidence = $refs,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "ticket_id": ticket_id,
                "org_id": org_id,
                "refs": refs,
                "src": atom.get("source_system", "work_edge_linker"),
                "event_time": _event_time(atom),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "IMPLEMENTS").inc(n)

    async def _link_person(
        self,
        ticket_id: str,
        org_id: int,
        person_ref: str,
        atom: Mapping[str, Any],
        *,
        edge: str = "ASSIGNED_TO",
    ) -> None:
        n = await neo.write(
            f"""
            MATCH (t:Atom {{id: $ticket_id, org_id: $org_id, type: 'ticket'}})
            MATCH (p:Atom {{org_id: $org_id, type: 'person'}})
            WITH t, p, toLower($person_ref) AS ref,
                 apoc.convert.fromJsonMap(coalesce(p.payload, '{{}}')) AS pl
            WHERE ref <> '' AND (
                toLower(coalesce(pl.display_name, '')) = ref OR
                toLower(coalesce(pl.real_name, '')) = ref OR
                toLower(coalesce(pl.email, '')) = ref OR
                toLower(coalesce(p.id, '')) CONTAINS ref
            )
            MERGE (t)-[r:{edge} {{org_id: $org_id}}]->(p)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.75,
                          r.detection_method = 'person_name_match',
                          r.evidence = $person_ref,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "ticket_id": ticket_id,
                "org_id": org_id,
                "person_ref": person_ref,
                "src": atom.get("source_system", "work_edge_linker"),
                "event_time": _event_time(atom),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, edge).inc(n)

    async def _link_work_scope(
        self,
        ticket_id: str,
        org_id: int,
        source: str,
        scope_ref: str,
        atom: Mapping[str, Any],
    ) -> None:
        scope_id = f"work_scope_{org_id}_{source}_{scope_ref}"
        n = await neo.write(
            """
            MATCH (t:Atom {id: $ticket_id, org_id: $org_id, type: 'ticket'})
            MERGE (scope:Atom {id: $scope_id, org_id: $org_id, type: 'work_scope'})
            ON CREATE SET scope.schema_version = 'atom.v1',
                          scope.source_system = $src,
                          scope.detection_method = 'deterministic',
                          scope.confidence = 0.9,
                          scope.event_time = datetime($event_time),
                          scope.ingest_time = datetime(),
                          scope.valid_from = datetime(),
                          scope.payload = $payload
            MERGE (t)-[r:SCOPED_TO {org_id: $org_id}]->(scope)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.9,
                          r.detection_method = 'ticket_component_match',
                          r.evidence = $scope_ref,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "ticket_id": ticket_id,
                "org_id": org_id,
                "scope_id": scope_id,
                "scope_ref": scope_ref,
                "src": atom.get("source_system", "work_edge_linker"),
                "event_time": _event_time(atom),
                "payload": json.dumps(
                    {
                        "external_id": scope_ref,
                        "source": source,
                        "name": scope_ref,
                    }
                ),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "SCOPED_TO").inc(n)

    async def _link_work_parent(
        self,
        *,
        child_id: str,
        org_id: int,
        parent_type: str,
        parent_external_id: str,
        source: str,
        edge: str,
        atom: Mapping[str, Any],
    ) -> None:
        n = await neo.write(
            f"""
            MATCH (child:Atom {{id: $child_id, org_id: $org_id}})
            MATCH (parent:Atom {{org_id: $org_id, type: $parent_type}})
            WITH child, parent, apoc.convert.fromJsonMap(coalesce(parent.payload, '{{}}')) AS pl
            WHERE pl.external_id = $parent_external_id
               OR parent.id = $parent_atom_id
            MERGE (child)-[r:{edge} {{org_id: $org_id}}]->(parent)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.9,
                          r.detection_method = 'payload_foreign_key',
                          r.evidence = $parent_external_id,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "child_id": child_id,
                "org_id": org_id,
                "parent_type": parent_type,
                "parent_external_id": parent_external_id,
                "parent_atom_id": f"{parent_type}_{org_id}_{source}_{parent_external_id}",
                "src": atom.get("source_system", "work_edge_linker"),
                "event_time": _event_time(atom),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, edge).inc(n)

    async def _link_epic_ticket_refs(self, atom: Mapping[str, Any], org_id: int) -> None:
        payload = _payload(atom)
        for ticket_external_id in payload.get("ticket_ids") or []:
            await self._link_work_parent(
                child_id=str(atom.get("id") or ""),
                org_id=org_id,
                parent_type="ticket",
                parent_external_id=str(ticket_external_id),
                source=str(payload.get("source") or "other"),
                edge="REFERENCES_TICKET",
                atom=atom,
            )

    async def _link_sprint_ticket_refs(self, atom: Mapping[str, Any], org_id: int) -> None:
        payload = _payload(atom)
        for ticket_external_id in payload.get("ticket_ids") or []:
            await self._link_work_parent(
                child_id=str(atom.get("id") or ""),
                org_id=org_id,
                parent_type="ticket",
                parent_external_id=str(ticket_external_id),
                source=str(payload.get("source") or "other"),
                edge="REFERENCES_TICKET",
                atom=atom,
            )
