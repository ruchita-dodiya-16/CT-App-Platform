"""Backfill readiness recomputes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from linkers.linkers.change_edge_linker import ChangeEdgeLinker
from linkers.linkers.neo4j_client import neo


@dataclass(frozen=True)
class BackfillReport:
    scanned: int
    enqueued: int
    dry_run: bool


async def main(*, org_id: int | None = None, since_days: int = 90, dry_run: bool = False) -> BackfillReport:
    params: dict[str, Any] = {"since_days": since_days}
    where = "WHERE c.event_time >= datetime() - duration({days: $since_days})"
    if org_id is not None:
        where += " AND c.org_id = $org_id"
        params["org_id"] = org_id
    rows = await neo.run(
        f"""
        MATCH (c:Atom {{type:'change'}})
        {where}
        RETURN c.id AS change_id, c.org_id AS org_id, c.event_time AS event_time
        """,
        params,
    )
    if not dry_run:
        linker = ChangeEdgeLinker()
        for row in rows:
            await linker._recompute_readiness(  # noqa: SLF001
                str(row["change_id"]),
                int(row["org_id"]),
                triggering_atom_id="backfill",
                triggering_event_kind="scheduled",
                event_time=row["event_time"],
            )
    return BackfillReport(scanned=len(rows), enqueued=0 if dry_run else len(rows), dry_run=dry_run)
