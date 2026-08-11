"""Soft change_id match by (path overlap, author, time window).

Looks at open ChangeAtoms in the last 14 days. Returns (change_id, confidence)
or None.
"""

from __future__ import annotations

from extractors._framework.neo4j_writer import Neo4jWriter

_LOOKBACK_DAYS = 14


async def find_similar_change(
    *,
    writer: Neo4jWriter,
    org_id: int,
    paths: list[str],
    actor: str | None,
) -> tuple[str, float] | None:
    if not paths:
        return None
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND coalesce(c.status, 'intent') IN ['intent','planning','implementing','reviewing']
      AND c.event_time >= datetime() - duration({days: $lookback})
    OPTIONAL MATCH (c)-[:HAS_DECISION|ADDRESSES|HAS_PLAN_CHECK]->(n:Atom)
      WHERE n.org_id = $org_id
    WITH c, n, head(apoc.convert.fromJsonList(coalesce(n.files_json, '[]'))) AS raw_file
    WITH c, collect(DISTINCT
        coalesce(n.path, '') +
        '|' +
        coalesce(
            CASE WHEN raw_file IS NULL THEN ''
                 WHEN raw_file IS :: STRING THEN raw_file
                 ELSE raw_file.path END,
            ''
        )
      ) AS touched
    WITH c, [t IN touched WHERE t <> '|'] AS touched
    UNWIND $paths AS p
    WITH c, touched, p,
         size([t IN touched WHERE t CONTAINS p OR p CONTAINS t]) AS hits
    WITH c, sum(hits) AS total_hits, count(DISTINCT p) AS np
    WHERE total_hits > 0
    RETURN c.id AS change_id,
           coalesce(c.primary_owner, '') AS owner,
           total_hits, np
    ORDER BY total_hits DESC LIMIT 1
    """
    async with writer.driver.session() as session:
        result = await session.run(
            cypher,
            {"org_id": org_id, "paths": paths, "lookback": _LOOKBACK_DAYS},
        )
        row = await result.single()
    if not row:
        return None
    confidence = min(0.79, 0.4 + (row["total_hits"] / max(1, row["np"])) * 0.2)
    if actor and row["owner"] and actor == row["owner"]:
        confidence = min(0.79, confidence + 0.15)
    return row["change_id"], confidence


async def find_recent_change_for_incident(
    *,
    writer: Neo4jWriter,
    org_id: int,
    affected_paths: list[str],
    affected_services: list[str],
    days: int = 30,
) -> tuple[str, float] | None:
    """Incident back-link — find the most-recent matching Change."""
    if not (affected_paths or affected_services):
        return None
    cypher = """
    MATCH (c:ChangeAtom)
    WHERE c.org_id = $org_id
      AND c.superseded_by IS NULL
      AND c.event_time >= datetime() - duration({days: $days})
      AND (
            any(s IN apoc.convert.fromJsonList(coalesce(c.affected_services_json, '[]'))
                WHERE s IN $services)
            OR any(p IN $paths WHERE
                any(f IN apoc.convert.fromJsonList(coalesce(c.affected_paths_json, '[]'))
                    WHERE f CONTAINS p))
          )
    RETURN c.id AS change_id, c.event_time AS et
    ORDER BY c.event_time DESC LIMIT 1
    """
    async with writer.driver.session() as session:
        result = await session.run(
            cypher,
            {
                "org_id": org_id,
                "paths": affected_paths or [],
                "services": affected_services or [],
                "days": days,
            },
        )
        row = await result.single()
    if not row:
        return None
    return row["change_id"], 0.7
