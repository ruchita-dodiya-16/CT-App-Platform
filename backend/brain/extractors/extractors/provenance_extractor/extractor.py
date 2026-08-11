"""ProvenanceAtom passthrough plus lineage edge materialization."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    WebhookExtractor,
)


class ProvenanceExtractor(WebhookExtractor):
    name = "provenance_extractor"
    consume_topics = ("atoms.provenance",)
    reemit_atoms = False
    pii_allowlist = (
        "agent_id",
        "agent_kind",
        "model_id",
        "output_kind",
        "oversight_model",
    )

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        if raw.get("type") != "provenance":
            return ExtractorResult()
        return ExtractorResult(atoms=[dict(raw)])

    async def handle(
        self, raw: Mapping[str, Any], ctx: ExtractorContext, *, retries: int = 3
    ) -> None:
        await super().handle(raw, ctx, retries=retries)
        if raw.get("type") != "provenance" or self._writer is None:
            return
        if self._batch is not None:
            await self._batch.flush()
        await self._materialize_lineage(raw, ctx.org_id)

    async def _materialize_lineage(self, raw: Mapping[str, Any], org_id: int) -> None:
        provenance_id = str(raw.get("id") or "")
        if not provenance_id:
            return

        edges = [
            e
            for e in raw.get("edges", [])
            if isinstance(e, Mapping)
            and e.get("src_id")
            and e.get("dst_id")
            and e.get("type")
        ]
        change_id = raw.get("change_id")

        async with self._writer.driver.session() as session:
            if change_id:
                await session.run(
                    """
                    MATCH (p:Atom {id: $pid, org_id: $org_id})
                    MATCH (c:Atom {id: $cid, org_id: $org_id, type: 'change'})
                    MERGE (p)-[r:PRODUCED_OUTPUT {org_id: $org_id}]->(c)
                    ON CREATE SET r.source_system = $source_system,
                                  r.confidence = $confidence,
                                  r.detection_method = $detection_method,
                                  r.event_time = datetime(),
                                  r.ingest_time = datetime()
                    """,
                    {
                        "pid": provenance_id,
                        "cid": change_id,
                        "org_id": org_id,
                        "source_system": raw.get(
                            "source_system", "provenance_extractor"
                        ),
                        "confidence": float(raw.get("confidence", 1.0)),
                        "detection_method": raw.get(
                            "detection_method", "deterministic"
                        ),
                    },
                )

            for edge in edges:
                edge_type = str(edge["type"])
                if edge_type not in {"CONSUMED_CONTEXT", "APPLIED_POLICY", "TRIGGERED_BY"}:
                    continue
                await session.run(
                    f"""
                    MATCH (src:Atom {{id: $src_id, org_id: $org_id}})
                    MATCH (dst:Atom {{id: $dst_id, org_id: $org_id}})
                    MERGE (src)-[r:{edge_type} {{org_id: $org_id}}]->(dst)
                    ON CREATE SET r.source_system = $source_system,
                                  r.confidence = $confidence,
                                  r.detection_method = $detection_method,
                                  r.event_time = datetime(),
                                  r.ingest_time = datetime()
                    """,
                    {
                        "src_id": edge["src_id"],
                        "dst_id": edge["dst_id"],
                        "org_id": org_id,
                        "source_system": raw.get(
                            "source_system", "provenance_extractor"
                        ),
                        "confidence": float(raw.get("confidence", 1.0)),
                        "detection_method": raw.get(
                            "detection_method", "deterministic"
                        ),
                    },
                )
