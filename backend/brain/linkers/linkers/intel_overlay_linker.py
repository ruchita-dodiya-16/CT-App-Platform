"""intel_overlay_linker — DependencyAtom → ExternalIntelAtom (CVE/GHSA/EPSS/KEV)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from linkers._base import RealTimeLinker
from linkers.metrics import LINKER_EDGES
from linkers.neo4j_client import neo


def _safe_event_time(val: Any) -> str:
    s = str(val).strip() if val is not None else ""
    if not s or s == "None":
        return datetime.now(UTC).isoformat()
    if isinstance(val, (int, float)) or s.isdigit():
        try:
            return datetime.fromtimestamp(float(s) / 1000.0, tz=UTC).isoformat()
        except (OverflowError, ValueError):
            return datetime.now(UTC).isoformat()
    return s


class IntelOverlayLinker(RealTimeLinker):
    name = "intel_overlay_linker"
    consume_topics = (
        "atoms.dependency",
        "atoms.threat",
        "atoms.external_intel",
        "atoms.exploitability",
        "atoms.known_exploited",
        "atoms.cwe",
        "atoms.mitre_technique",
        "atoms.mitre_capec",
        "atoms.adversarial_ai",
        "atoms.defensive_technique",
        "atoms.compliance_framework",
    )

    async def link(self, atom: Mapping[str, Any]) -> None:
        atype = atom.get("type")
        if atype == "dependency":
            await self._link_dep(atom)
            await self._link_dep_framework_context(atom)
            await self._project_change_external_context(int(atom.get("org_id") or 0))
        elif atype == "threat":
            await self._link_threat_framework_context(atom)
            await self._project_change_external_context(int(atom.get("org_id") or 0))
        else:
            # External feed → if it carries a CVE id, find dependencies that match.
            await self._link_intel(atom)
            await self._link_external_to_existing(atom)

    async def _link_dep(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        payload = atom.get("payload") or {}
        ecosystem = payload.get("ecosystem")
        package = payload.get("name") or payload.get("package")
        if not (org_id and package):
            return
        # Match any external_intel atom whose payload mentions this package@version.
        n = await neo.write(
            """
            MATCH (d:Atom {id: $did, org_id: $org_id})
            MATCH (i:Atom)
            WHERE i.org_id = 0 AND i.type IN ['external_intel','known_exploited','exploitability']
              AND any(a IN coalesce(apoc.convert.fromJsonMap(i.payload).affected, [])
                  WHERE a.package.name = $pkg
                  AND ($eco IS NULL OR a.package.ecosystem = $eco))
            MERGE (d)-[r:INTRODUCES_RISK {org_id: $org_id}]->(i)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.85,
                          r.detection_method = 'deterministic',
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "did": atom["id"],
                "org_id": org_id,
                "pkg": package,
                "eco": ecosystem,
                "src": atom.get("source_system", "intel_overlay_linker"),
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "INTRODUCES_RISK").inc(n)

    async def _link_dep_framework_context(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        if org_id <= 0:
            return
        n = await neo.write(
            """
            MATCH (d:Atom {id: $did, org_id: $org_id, type: 'dependency'})
            MATCH (ctx:Atom)
            WHERE ctx.org_id = 0
              AND ctx.id IN ['owasp_A06_2021', 'cis_CIS_7', 'nist_DE_CM', 'attack_T1195.001']
            MERGE (d)-[r:MAPS_TO {org_id: $org_id}]->(ctx)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.75,
                          r.detection_method = 'deterministic_category',
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "did": atom["id"],
                "org_id": org_id,
                "src": self.name,
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "MAPS_TO").inc(n)

    async def _link_threat_framework_context(self, atom: Mapping[str, Any]) -> None:
        org_id = int(atom.get("org_id") or 0)
        if org_id <= 0:
            return
        rules = [
            ("sql|injection|cwe-89", ["owasp_A03_2021", "cwe_CWE_89"]),
            ("command injection|shell injection|cwe-78|cwe-77", ["owasp_A03_2021", "cwe_CWE_78", "cwe_CWE_77"]),
            ("weak cryptographic|md5|sha-1|sha1|cryptographic", ["owasp_A02_2021"]),
            ("hardcoded credential|hardcoded secret|cwe-798", ["owasp_A05_2021", "cwe_CWE_798"]),
            ("deserialization|pickle|yaml.load|cwe-502", ["owasp_A08_2021", "cwe_CWE_502"]),
            ("sql|injection|command", ["capec_CAPEC-108", "capec_CAPEC-137"]),
            ("credential|authentication|authorization|secret", ["d3fend_D3-TAAN", "d3fend_D3-CCSA"]),
        ]
        for regex, target_ids in rules:
            n = await neo.write(
                """
                MATCH (t:Atom {id: $tid, org_id: $org_id, type: 'threat'})
                WITH t, toLower(coalesce(t.evidence, '') + ' ' + coalesce(t.payload, '')) AS text
                WHERE text =~ ('.*(' + $regex + ').*')
                MATCH (ctx:Atom)
                WHERE ctx.org_id = 0 AND ctx.id IN $target_ids
                MERGE (t)-[r:MAPS_TO {org_id: $org_id}]->(ctx)
                ON CREATE SET r.source_system = $src,
                              r.confidence = 0.8,
                              r.detection_method = 'deterministic_category',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "tid": atom["id"],
                    "org_id": org_id,
                    "regex": regex,
                    "target_ids": target_ids,
                    "src": self.name,
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, "MAPS_TO").inc(n)

    async def _link_intel(self, atom: Mapping[str, Any]) -> None:
        # Per-tenant projection: find dependency atoms in any tenant that
        # match this CVE / package; create per-tenant INTRODUCES_RISK edges.
        payload = atom.get("payload") or {}
        cve = payload.get("cve_id")
        if not cve:
            cve_ids = payload.get("cve_ids") or []
            if cve_ids:
                cve = cve_ids[0]
        if not cve:
            return
        n = await neo.write(
            """
            MATCH (i:Atom {id: $iid})
            MATCH (d:Atom {type: 'dependency'})
            WHERE $cve IN apoc.convert.fromJsonList(coalesce(d.known_cves_json, '[]'))
            MERGE (d)-[r:INTRODUCES_RISK {org_id: d.org_id}]->(i)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.9,
                          r.detection_method = 'deterministic',
                          r.event_time = datetime($event_time),
                          r.ingest_time = datetime()
            """,
            {
                "iid": atom["id"],
                "cve": cve,
                "src": atom.get("source_system", "intel_overlay_linker"),
                "event_time": _safe_event_time(atom.get("event_time")),
            },
        )
        if n:
            LINKER_EDGES.labels(self.name, "INTRODUCES_RISK").inc(n)

    async def _link_external_to_existing(self, atom: Mapping[str, Any]) -> None:
        # When a framework/feed atom arrives after tenant context already exists,
        # repair deterministic tenant links for the affected source.
        if atom.get("id") in {"owasp_A06_2021", "cis_CIS_7", "nist_DE_CM", "attack_T1195.001"}:
            n = await neo.write(
                """
                MATCH (d:Atom {type: 'dependency'})
                WHERE d.org_id > 0
                MATCH (ctx:Atom {id: $ctx_id, org_id: 0})
                MERGE (d)-[r:MAPS_TO {org_id: d.org_id}]->(ctx)
                ON CREATE SET r.source_system = $src,
                              r.confidence = 0.75,
                              r.detection_method = 'deterministic_category',
                              r.event_time = datetime($event_time),
                              r.ingest_time = datetime()
                """,
                {
                    "ctx_id": atom["id"],
                    "src": self.name,
                    "event_time": _safe_event_time(atom.get("event_time")),
                },
            )
            if n:
                LINKER_EDGES.labels(self.name, "MAPS_TO").inc(n)

    async def _project_change_external_context(self, org_id: int) -> None:
        if org_id <= 0:
            return
        n = await neo.write(
            """
            MATCH (c:Atom {org_id: $org_id, type: 'change'})-[:INTRODUCES_RISK|INCLUDES_DEPENDENCY]->(local:Atom)
            MATCH (local)-[:MAPS_TO|INTRODUCES_RISK]->(ctx:Atom)
            WHERE ctx.org_id = 0
            MERGE (c)-[r:HAS_EXTERNAL_CONTEXT {org_id: $org_id}]->(ctx)
            ON CREATE SET r.source_system = $src,
                          r.confidence = 0.75,
                          r.detection_method = 'deterministic_transitive',
                          r.event_time = datetime(),
                          r.ingest_time = datetime()
            """,
            {"org_id": org_id, "src": self.name},
        )
        if n:
            LINKER_EDGES.labels(self.name, "HAS_EXTERNAL_CONTEXT").inc(n)
