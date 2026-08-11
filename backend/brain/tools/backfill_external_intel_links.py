"""Idempotently connect shared external intelligence to tenant graph context.

This does not seed external data. It links already-ingested feed atoms
(`org_id=0`) to tenant threats/dependencies/changes using deterministic
identifiers and conservative category mappings.

Usage:
    python -m tools.backfill_external_intel_links --org-id 1
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from linkers.neo4j_client import neo


async def _write(label: str, cypher: str, params: dict[str, Any]) -> int:
    count = await neo.write(cypher, params)
    print(f"{label}: {count}")
    return count


async def _run(org_id: int) -> None:
    params = {"org_id": org_id}
    total = 0

    total += await _write(
        "threat_to_cwe",
        """
        MATCH (t:Atom {org_id: $org_id, type: 'threat'})
        MATCH (cwe:Atom {org_id: 0, type: 'cwe'})
        WITH t, cwe,
             toLower(coalesce(t.evidence, '') + ' ' + coalesce(t.payload, '')) AS text,
             toLower(replace(cwe.id, 'cwe_', '')) AS cwe_token
        WHERE text CONTAINS toLower(replace(cwe_token, '_', '-'))
           OR text CONTAINS cwe_token
        MERGE (t)-[r:MAPS_TO {org_id: $org_id}]->(cwe)
        ON CREATE SET r.source_system = 'external_intel_backfill',
                      r.confidence = 1.0,
                      r.detection_method = 'deterministic',
                      r.event_time = datetime(),
                      r.ingest_time = datetime()
        """,
        params,
    )

    total += await _write(
        "cve_intel_to_dependency",
        """
        MATCH (d:Atom {org_id: $org_id, type: 'dependency'})
        WITH d, apoc.convert.fromJsonMap(
            CASE WHEN trim(coalesce(d.payload, '')) STARTS WITH '{' THEN d.payload ELSE '{}' END
        ) AS dp
        MATCH (i:Atom)
        WHERE i.org_id = 0
          AND i.type IN ['external_intel', 'known_exploited', 'exploitability']
        WITH d, dp,
             CASE
               WHEN dp.name CONTAINS '==' THEN split(dp.name, '==')[0]
               ELSE dp.name
             END AS dep_name,
             CASE
               WHEN dp.ecosystem IS NULL THEN NULL
               ELSE toLower(dp.ecosystem)
             END AS dep_ecosystem,
             i, apoc.convert.fromJsonMap(
            CASE WHEN trim(coalesce(i.payload, '')) STARTS WITH '{' THEN i.payload ELSE '{}' END
        ) AS ip
        WHERE any(a IN coalesce(ip.affected, [])
                  WHERE toLower(a.package.name) = toLower(dep_name)
                    AND (dep_ecosystem IS NULL OR toLower(a.package.ecosystem) = dep_ecosystem))
           OR toLower(coalesce(ip.package, ip.name, '')) = toLower(dep_name)
        MERGE (d)-[r:INTRODUCES_RISK {org_id: $org_id}]->(i)
        ON CREATE SET r.source_system = 'external_intel_backfill',
                      r.confidence = 0.85,
                      r.detection_method = 'deterministic',
                      r.event_time = datetime(),
                      r.ingest_time = datetime()
        """,
        params,
    )

    category_rules = [
        ("sql_injection", "sql|injection|cwe-89", ["owasp_A03_2021", "cwe_CWE_89"]),
        ("command_injection", "command injection|shell injection|cwe-78|cwe-77", ["owasp_A03_2021", "cwe_CWE_78", "cwe_CWE_77"]),
        ("weak_crypto", "weak cryptographic|md5|sha-1|sha1|cryptographic", ["owasp_A02_2021"]),
        ("hardcoded_secret", "hardcoded credential|hardcoded secret|cwe-798", ["owasp_A05_2021", "cwe_CWE_798"]),
        ("deserialization", "deserialization|pickle|yaml.load|cwe-502", ["owasp_A08_2021", "cwe_CWE_502"]),
        ("attack_dependency", "dependency|package|supply chain|vulnerable", ["attack_T1195.001"]),
        ("capec_injection", "sql|injection|command", ["capec_CAPEC-108", "capec_CAPEC-137"]),
        ("d3fend_auth", "credential|authentication|authorization|secret", ["d3fend_D3-TAAN", "d3fend_D3-CCSA"]),
    ]
    for name, regex, target_ids in category_rules:
        total += await _write(
            f"threat_category_{name}",
            """
            MATCH (t:Atom {org_id: $org_id, type: 'threat'})
            WITH t, toLower(coalesce(t.evidence, '') + ' ' + coalesce(t.payload, '')) AS text
            WHERE text =~ ('.*(' + $regex + ').*')
            MATCH (ctx:Atom)
            WHERE ctx.org_id = 0 AND ctx.id IN $target_ids
            MERGE (t)-[r:MAPS_TO {org_id: $org_id}]->(ctx)
            ON CREATE SET r.source_system = 'external_intel_backfill',
                          r.confidence = 0.8,
                          r.detection_method = 'deterministic_category',
                          r.event_time = datetime(),
                          r.ingest_time = datetime()
            """,
            {**params, "regex": regex, "target_ids": target_ids},
        )

    total += await _write(
        "dependency_to_component_frameworks",
        """
        MATCH (d:Atom {org_id: $org_id, type: 'dependency'})
        MATCH (ctx:Atom)
        WHERE ctx.org_id = 0
          AND ctx.id IN ['owasp_A06_2021', 'cis_CIS_7', 'nist_DE_CM', 'attack_T1195.001']
        MERGE (d)-[r:MAPS_TO {org_id: $org_id}]->(ctx)
        ON CREATE SET r.source_system = 'external_intel_backfill',
                      r.confidence = 0.75,
                      r.detection_method = 'deterministic_category',
                      r.event_time = datetime(),
                      r.ingest_time = datetime()
        """,
        params,
    )

    total += await _write(
        "cve_context_to_exploit_feeds",
        """
        MATCH (c:Atom {org_id: $org_id, type: 'change'})-[:HAS_EXTERNAL_CONTEXT]->(i:Atom {org_id: 0})
        WHERE i.type IN ['external_intel', 'known_exploited', 'exploitability']
          AND i.source_system IN ['osv', 'ghsa', 'nvd', 'nvd_extractor']
        WITH c, i, apoc.convert.fromJsonMap(
            CASE WHEN trim(coalesce(i.payload, '')) STARTS WITH '{' THEN i.payload ELSE '{}' END
        ) AS ip
        WITH c, i, coalesce(ip.cve_id, ip.cve, head(coalesce(ip.cve_ids, []))) AS cve_id
        WHERE cve_id IS NOT NULL
        WITH c, i, cve_id LIMIT 1000
        MATCH (ctx:Atom {org_id: 0})
        WHERE ctx.type IN ['known_exploited', 'exploitability']
          AND coalesce(ctx.payload, '') CONTAINS ('"' + cve_id + '"')
        MERGE (c)-[r:HAS_EXTERNAL_CONTEXT {org_id: $org_id}]->(ctx)
        ON CREATE SET r.source_system = 'external_intel_backfill',
                      r.confidence = 0.8,
                      r.detection_method = 'deterministic_cve',
                      r.event_time = datetime(),
                      r.ingest_time = datetime()
        MERGE (i)-[ri:RELATED_INTEL {org_id: 0}]->(ctx)
        ON CREATE SET ri.source_system = 'external_intel_backfill',
                      ri.confidence = 0.9,
                      ri.detection_method = 'deterministic_cve',
                      ri.event_time = datetime(),
                      ri.ingest_time = datetime()
        """,
        params,
    )

    total += await _write(
        "change_to_external_context",
        """
        MATCH (c:Atom {org_id: $org_id, type: 'change'})-[:INTRODUCES_RISK|INCLUDES_DEPENDENCY]->(local:Atom)
        MATCH (local)-[:MAPS_TO|INTRODUCES_RISK]->(ctx:Atom)
        WHERE ctx.org_id = 0
        MERGE (c)-[r:HAS_EXTERNAL_CONTEXT {org_id: $org_id}]->(ctx)
        ON CREATE SET r.source_system = 'external_intel_backfill',
                      r.confidence = 0.75,
                      r.detection_method = 'deterministic_transitive',
                      r.event_time = datetime(),
                      r.ingest_time = datetime()
        """,
        params,
    )

    print(f"total relationships created: {total}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org-id", type=int, required=True)
    args = parser.parse_args()
    asyncio.run(_run(args.org_id))


if __name__ == "__main__":
    main()
