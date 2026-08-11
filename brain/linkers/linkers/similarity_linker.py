"""similarity_linker — kNN MITRE/CWE/Change pairs via pgvector.

Reads embeddings from the `embeddings` table (postgres-brain), computes top-k
neighbors, and writes `:SIMILAR_TO` / `:SIMILAR_CHANGE` edges in Neo4j.
"""

from __future__ import annotations

import logging

import asyncpg

from linkers.config import get_settings
from linkers.metrics import LINKER_EDGES, LINKER_ERRORS
from linkers.neo4j_client import neo

log = logging.getLogger(__name__)


async def _pool() -> asyncpg.Pool:
    s = get_settings()
    return await asyncpg.create_pool(s.POSTGRES_BRAIN_DSN, min_size=1, max_size=4)


async def link_atom_similarity(*, atom_id: str, org_id: int, k: int = 10) -> int:
    """Find top-k neighbors for an atom and write SIMILAR_TO edges."""
    pool = await _pool()
    try:
        async with pool.acquire() as conn:
            seed = await conn.fetchrow(
                "SELECT vector FROM embeddings WHERE atom_id=$1 AND org_id=$2",
                atom_id,
                org_id,
            )
            if not seed:
                return 0
            rows = await conn.fetch(
                """
                SELECT atom_id, org_id, 1 - (vector <=> $1) AS similarity
                FROM embeddings
                WHERE atom_id <> $2
                ORDER BY vector <=> $1
                LIMIT $3
                """,
                seed["vector"],
                atom_id,
                k,
            )
        edges_written = 0
        for r in rows:
            n = await neo.write(
                """
                MATCH (a:Atom {id: $aid, org_id: $org_id})
                MATCH (b:Atom {id: $bid})
                MERGE (a)-[s:SIMILAR_TO {org_id: $org_id}]->(b)
                ON CREATE SET s.similarity = $sim,
                              s.source_system = 'similarity_linker',
                              s.detection_method = 'deterministic',
                              s.confidence = $sim,
                              s.ingest_time = datetime()
                ON MATCH SET s.similarity = $sim
                """,
                {
                    "aid": atom_id,
                    "bid": r["atom_id"],
                    "org_id": org_id,
                    "sim": float(r["similarity"]),
                },
            )
            edges_written += n
        if edges_written:
            LINKER_EDGES.labels("similarity_linker", "SIMILAR_TO").inc(edges_written)
        return edges_written
    except Exception as exc:
        LINKER_ERRORS.labels("similarity_linker", type(exc).__name__).inc()
        raise
    finally:
        await pool.close()
