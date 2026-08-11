"""ownership_linker — nightly batch from commit history → OWNED_BY + ChangeAtom.primary_owner."""

from __future__ import annotations

import json
import logging
from collections import Counter

from linkers.config import get_settings
from linkers.metrics import LINKER_EDGES
from linkers.neo4j_client import neo

log = logging.getLogger(__name__)


async def run_ownership() -> int:
    """Find files & services and assign their primary author over the last N days."""
    s = get_settings()
    days = s.OWNERSHIP_LOOKBACK_DAYS
    files = await neo.run(
        """
        MATCH (c:Atom {type: 'code'})
        OPTIONAL MATCH (c)<-[:ADDRESSES]-(d:Atom {type: 'decision'})
        WHERE d.event_time >= datetime() - duration({days: $days})
        WITH c, collect(apoc.convert.fromJsonMap(coalesce(d.payload, '{}')).actor) AS authors
        WHERE size(authors) > 0
        RETURN c.id AS id, c.org_id AS org_id, authors
        """,
        {"days": days},
    )
    edges = 0
    for row in files:
        if not row.get("authors"):
            continue
        primary = Counter([a for a in row["authors"] if a]).most_common(1)
        if not primary:
            continue
        actor = primary[0][0]
        person_id = f"per_{row['org_id']}_{actor}"
        await neo.write(
            """
            MERGE (p:Atom {id: $pid, org_id: $org_id})
            ON CREATE SET p.type = 'person',
                          p.payload = $payload_json,
                          p.source_system = 'ownership_linker',
                          p.detection_method = 'deterministic',
                          p.confidence = 1.0,
                          p.event_time = datetime(),
                          p.ingest_time = datetime(),
                          p.valid_from = datetime()
            """,
            {
                "pid": person_id,
                "org_id": row["org_id"],
                "payload_json": json.dumps(
                    {
                        "handle": actor,
                        "primary_email": None,
                        "summary": actor,
                    }
                ),
            },
        )
        n = await neo.write(
            """
            MATCH (c:Atom {id: $cid, org_id: $org_id})
            MATCH (p:Atom {id: $pid, org_id: $org_id})
            MERGE (c)-[r:OWNED_BY {org_id: $org_id}]->(p)
            ON CREATE SET r.source_system = 'ownership_linker',
                          r.confidence = 0.85,
                          r.detection_method = 'commit_history',
                          r.event_time = datetime(),
                          r.ingest_time = datetime()
            """,
            {"cid": row["id"], "org_id": row["org_id"], "pid": person_id},
        )
        edges += n

    # Resolve ChangeAtom.primary_owner from the most-frequent OWNED_BY of touched files.
    await neo.write(
        """
        MATCH (chg:Atom {type: 'change'})
        OPTIONAL MATCH (chg)-[:HAS_DECISION]->(:Atom)-[:ADDRESSES]->(c:Atom)-[:OWNED_BY]->(p:Atom)
        WITH chg, p, count(*) AS hits
        ORDER BY hits DESC
        WITH chg, head(collect(p.id)) AS primary
        WHERE primary IS NOT NULL
        WITH chg, primary, apoc.convert.fromJsonMap(coalesce(chg.payload, '{}')) AS pl
        SET chg.primary_owner = primary,
            chg.payload = apoc.convert.toJson(apoc.map.merge(pl, {primary_owner: primary}))
        """
    )
    if edges:
        LINKER_EDGES.labels("ownership_linker", "OWNED_BY").inc(edges)
    return edges
