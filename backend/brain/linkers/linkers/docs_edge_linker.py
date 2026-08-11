"""DocsEdgeLinker — semantic edges for knowledge-base atoms."""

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


class DocsEdgeLinker(RealTimeLinker):
    name = "docs_edge_linker"
    consume_topics = (
        "atoms.document",
        "atoms.adr",
        "atoms.rfc",
        "atoms.pattern",
        "atoms.antipattern",
        "atoms.library_recommendation",
    )

    async def link(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        atom_id = str(atom.get("id") or "")
        atype = str(atom.get("type") or "")
        if org_id <= 0 or not atom_id:
            return
        payload = _payload(atom)
        await self._link_knowledge_source(atom, org_id, atom_id, payload)
        await self._link_change_context(atom, org_id, atom_id, payload)
        if atype == "adr":
            await self._link_adr(atom, org_id, atom_id, payload)
        elif atype == "pattern":
            await self._link_related_ids(atom, org_id, atom_id, payload.get("related_adr_ids") or [], "adr", "DERIVED_FROM")
        elif atype == "antipattern":
            if payload.get("safer_pattern_id"):
                await self._link_related_ids(
                    atom,
                    org_id,
                    atom_id,
                    [payload["safer_pattern_id"]],
                    "pattern",
                    "SAFER_ALTERNATIVE",
                )
        elif atype == "library_recommendation":
            await self._link_related_ids(atom, org_id, atom_id, payload.get("related_adr_ids") or [], "adr", "CITES_ADR")

    async def _link_change_context(
        self,
        atom: Mapping[str, Any],
        org_id: int,
        atom_id: str,
        payload: dict[str, Any],
    ) -> None:
        refs = [
            str(payload.get("url") or ""),
            str(payload.get("title") or ""),
            str(payload.get("external_id") or ""),
            *[str(v) for v in payload.get("linked_files_glob") or []],
            *_correlation_refs(payload.get("title"), payload.get("summary"), payload.get("body_excerpt"), payload.get("url")),
        ]
        refs = [ref.lower() for ref in refs if ref]
        if not refs:
            return
        n = await neo.write(
            """
            MATCH (d:Atom {id: $atom_id, org_id: $org_id})
            MATCH (c:Atom {org_id: $org_id, type: 'change'})
            WITH d, c, $refs AS refs, toLower(coalesce(c.payload, '') + ' ' + coalesce(c.id, '')) AS haystack
            WHERE any(ref IN refs WHERE ref <> '' AND haystack CONTAINS ref)
            MERGE (d)-[r:MOTIVATES {org_id: $org_id}]->(c)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.72,
                          r.detection_method = 'document_reference_match',
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "atom_id": atom_id,
                "org_id": org_id,
                "refs": refs,
                "src": atom.get("source_system", "docs_edge_linker"),
                "event_time": _event_time(atom),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "MOTIVATES").inc(n)

    async def _link_knowledge_source(
        self,
        atom: Mapping[str, Any],
        org_id: int,
        atom_id: str,
        payload: dict[str, Any],
    ) -> None:
        source = str(payload.get("source") or str(atom.get("source_system") or "docs_extractor:other").split(":")[-1])
        source = source.strip() or "other"
        source_id = f"knowledge_source_{org_id}_{source}"
        n = await neo.write(
            """
            MATCH (d:Atom {id: $atom_id, org_id: $org_id})
            MERGE (source:Atom {id: $source_id, org_id: $org_id, type: 'knowledge_source'})
            ON CREATE SET source.schema_version = 'atom.v1',
                          source.source_system = $src,
                          source.detection_method = 'deterministic',
                          source.confidence = 0.9,
                          source.event_time = datetime($event_time),
                          source.ingest_time = datetime(),
                          source.valid_from = datetime(),
                          source.payload = $payload
            MERGE (d)-[r:SOURCED_FROM {org_id: $org_id}]->(source)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.9,
                          r.detection_method = 'document_source_match',
                          r.evidence = $source,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "atom_id": atom_id,
                "org_id": org_id,
                "source_id": source_id,
                "source": source,
                "src": atom.get("source_system", "docs_edge_linker"),
                "event_time": _event_time(atom),
                "payload": json.dumps(
                    {
                        "external_id": source,
                        "source": source,
                        "name": source,
                    }
                ),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "SOURCED_FROM").inc(n)

    async def _link_adr(
        self,
        atom: Mapping[str, Any],
        org_id: int,
        atom_id: str,
        payload: dict[str, Any],
    ) -> None:
        if payload.get("superseded_by_adr_id"):
            await self._link_related_ids(
                atom,
                org_id,
                str(payload["superseded_by_adr_id"]),
                [atom_id, payload.get("external_id")],
                "adr",
                "SUPERSEDES",
                source_id_is_external=True,
            )
        await self._link_related_sources_to_current(
            atom,
            org_id,
            atom_id,
            payload.get("related_rfcs") or [],
            "rfc",
            "RELATES_TO",
        )

    async def _link_related_ids(
        self,
        atom: Mapping[str, Any],
        org_id: int,
        source_id: str,
        related_ids: list[Any],
        related_type: str,
        edge: str,
        *,
        source_id_is_external: bool = False,
    ) -> None:
        refs = [str(ref) for ref in related_ids if ref]
        if not source_id or not refs:
            return
        n = await neo.write(
            f"""
            MATCH (src:Atom {{org_id: $org_id}})
            WHERE (
                $source_id_is_external = false AND src.id = $source_id
            ) OR (
                $source_id_is_external = true AND src.type = $related_type
                AND (
                    src.id = $source_id
                    OR apoc.convert.fromJsonMap(coalesce(src.payload, '{{}}')).external_id = $source_id
                )
            )
            MATCH (dst:Atom {{org_id: $org_id, type: $related_type}})
            WITH src, dst, apoc.convert.fromJsonMap(coalesce(dst.payload, '{{}}')) AS pl
            WHERE dst.id IN $refs OR pl.external_id IN $refs
            MERGE (src)-[r:{edge} {{org_id: $org_id}}]->(dst)
            ON CREATE SET r.source_system = $src_system,
                          r.confidence = 0.9,
                          r.detection_method = 'payload_foreign_key',
                          r.evidence = $refs,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "org_id": org_id,
                "source_id": source_id,
                "source_id_is_external": source_id_is_external,
                "related_type": related_type,
                "refs": refs,
                "src_system": atom.get("source_system", "docs_edge_linker"),
                "event_time": _event_time(atom),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, edge).inc(n)

    async def _link_related_sources_to_current(
        self,
        atom: Mapping[str, Any],
        org_id: int,
        current_id: str,
        source_refs: list[Any],
        source_type: str,
        edge: str,
    ) -> None:
        refs = [str(ref) for ref in source_refs if ref]
        if not current_id or not refs:
            return
        n = await neo.write(
            f"""
            MATCH (current:Atom {{id: $current_id, org_id: $org_id}})
            MATCH (src:Atom {{org_id: $org_id, type: $source_type}})
            WITH current, src, apoc.convert.fromJsonMap(coalesce(src.payload, '{{}}')) AS pl
            WHERE src.id IN $refs OR pl.external_id IN $refs
            MERGE (src)-[r:{edge} {{org_id: $org_id}}]->(current)
            ON CREATE SET r.source_system = $src_system,
                          r.confidence = 0.9,
                          r.detection_method = 'payload_foreign_key',
                          r.evidence = $refs,
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "org_id": org_id,
                "current_id": current_id,
                "source_type": source_type,
                "refs": refs,
                "src_system": atom.get("source_system", "docs_edge_linker"),
                "event_time": _event_time(atom),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, edge).inc(n)
