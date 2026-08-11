"""One-shot ChangeAtom readiness payload migration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from linkers.linkers.neo4j_client import neo


@dataclass(frozen=True)
class MigrationReport:
    scanned: int
    updated: int
    dry_run: bool


async def main(*, org_id: int | None = None, dry_run: bool = False) -> MigrationReport:
    params: dict[str, Any] = {}
    where = ""
    if org_id is not None:
        where = "WHERE c.org_id = $org_id"
        params["org_id"] = org_id
    rows = await neo.run(
        f"""
        MATCH (c:Atom {{type:'change'}})
        {where}
        RETURN count(c) AS scanned
        """,
        params,
    )
    scanned = int((rows[0] if rows else {}).get("scanned") or 0)
    if not dry_run:
        await neo.write(
            f"""
            MATCH (c:Atom {{type:'change'}})
            {where}
            WITH c, apoc.convert.fromJsonMap(coalesce(c.payload, '{{}}')) AS pl
            WITH c, pl, CASE
                    WHEN pl.readiness_score IS NULL THEN 0
                    WHEN pl.readiness_score <= 1 THEN round(pl.readiness_score * 100)
                    ELSE pl.readiness_score
                END AS norm_score
            SET c.payload = apoc.convert.toJson(apoc.map.merge(pl, {{
                readiness_score: norm_score,
                readiness_weights_version: coalesce(pl.readiness_weights_version, 'prs_v2'),
                readiness_confidence: coalesce(pl.readiness_confidence, 0.0),
                last_readiness_snapshot_id: coalesce(pl.last_readiness_snapshot_id, null)
            }})),
                c.readiness_score = norm_score
            """,
            params,
        )
    return MigrationReport(scanned=scanned, updated=0 if dry_run else scanned, dry_run=dry_run)
