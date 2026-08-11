"""Idempotently repair change context links from existing graph atoms.

Usage:
    python -m tools.backfill_change_context_links --org-id 1
"""

from __future__ import annotations

import argparse
import asyncio
from typing import Any

from linkers.change_edge_linker import ChangeEdgeLinker
from linkers.neo4j_client import neo


async def _atoms_to_replay(org_id: int | None, limit: int) -> list[dict[str, Any]]:
    where = [
        "n.type IN ['discussion', 'decision', 'review', 'merge']",
        "n.superseded_by IS NULL",
    ]
    params: dict[str, Any] = {"limit": limit}
    if org_id is not None:
        where.append("n.org_id = $org_id")
        params["org_id"] = org_id
    rows = await neo.run(
        f"""
        MATCH (n:Atom)
        WHERE {" AND ".join(where)}
        RETURN n {{.*}} AS atom
        ORDER BY n.event_time DESC
        LIMIT $limit
        """,
        params,
    )
    return [dict(row["atom"]) for row in rows if row.get("atom")]


async def _run(org_id: int | None, limit: int, dry_run: bool) -> None:
    atoms = await _atoms_to_replay(org_id, limit)
    print(f"found {len(atoms)} candidate atoms")
    if dry_run:
        return

    linker = ChangeEdgeLinker()
    for atom in atoms:
        await linker.link(atom)
    print(f"replayed {len(atoms)} atoms through change_edge_linker")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--org-id", type=int, default=None)
    parser.add_argument("--limit", type=int, default=1000)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(_run(args.org_id, args.limit, args.dry_run))


if __name__ == "__main__":
    main()
