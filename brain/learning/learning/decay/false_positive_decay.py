"""On FeedbackAtom(verdict=false_positive), drop the source atom's confidence
and propagate decay to its vector neighbors (with a smaller multiplier)."""

from __future__ import annotations

import logging

from learning._db import neo

log = logging.getLogger(__name__)

_SOURCE_DROP = 0.5
_NEIGHBOR_DROP = 0.85


async def apply_false_positive_decay() -> int:
    driver = await neo()
    async with driver.session() as session:
        result = await session.run(
            """
            MATCH (f:Atom {type: 'feedback'})
            WITH f, apoc.convert.fromJsonMap(coalesce(f.payload, '{}')) AS fp
            WHERE fp.verdict = 'false_positive'
              AND coalesce(fp.applied, false) = false
            WITH f, fp LIMIT 500
            MATCH (target:Atom {id: fp.target_atom_id, org_id: f.org_id})
            SET target.confidence = target.confidence * $src_drop
            WITH f, fp, target
            OPTIONAL MATCH (target)-[:SIMILAR_TO]-(neigh:Atom)
            WHERE neigh.confidence > 0.1
            WITH f, fp, collect(neigh) AS neighs
            FOREACH (n IN [x IN neighs WHERE x IS NOT NULL] |
              SET n.confidence = n.confidence * $neigh_drop)
            SET f.payload = apoc.convert.toJson(apoc.map.merge(fp, {applied: true}))
            RETURN count(f) AS n
            """,
            {"src_drop": _SOURCE_DROP, "neigh_drop": _NEIGHBOR_DROP},
        )
        row = await result.single()
        n = int(row["n"]) if row else 0
        log.info("decay.false_positive", extra={"n": n})
        return n
