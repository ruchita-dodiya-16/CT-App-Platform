#!/usr/bin/env python3
"""Backfill Neo4j atom_embedding vectors for all atoms missing n.embedding.

Reads atom summaries from Neo4j, calls brain-embedder for vectors, writes
them back as n.embedding so the HNSW vector index becomes queryable.

Usage:
    docker exec brain-api python /app/tools/backfill_embeddings.py
  OR
    pip install neo4j httpx && python brain/tools/backfill_embeddings.py
"""
from __future__ import annotations

import asyncio
import os

import httpx
from neo4j import AsyncGraphDatabase

NEO4J_URI = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.environ.get("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "brain-neo4j-please-change")
EMBEDDER_URL = os.environ.get("BRAIN_EMBEDDER_URL", "http://localhost:9100")
BATCH = 32


async def main() -> None:
    driver = AsyncGraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))
    await driver.verify_connectivity()
    print(f"Connected to Neo4j at {NEO4J_URI}")

    async with driver.session() as session:
        result = await session.run(
            "MATCH (n:Atom) WHERE n.embedding IS NULL AND n.summary IS NOT NULL "
            "RETURN n.id AS id, n.org_id AS org_id, n.summary AS summary, n.title AS title "
            "LIMIT 500"
        )
        atoms = [dict(r) for r in await result.data()]

    if not atoms:
        print("All atoms already have embeddings — nothing to do.")
        await driver.close()
        return

    print(f"Found {len(atoms)} atoms without embeddings")

    async with httpx.AsyncClient(timeout=30) as http:
        for i in range(0, len(atoms), BATCH):
            batch = atoms[i : i + BATCH]
            texts = [
                f"{a['title'] or ''}: {a['summary'] or ''}" for a in batch
            ]
            resp = await http.post(
                f"{EMBEDDER_URL}/embed", json={"texts": texts}
            )
            if resp.status_code != 200:
                print(f"  Embedder error: {resp.status_code} {resp.text[:200]}")
                continue
            vectors = resp.json()["vectors"]
            dims = len(vectors[0])

            async with driver.session() as session:
                for atom, vec in zip(batch, vectors):
                    await session.run(
                        "MATCH (n:Atom {id: $id, org_id: $org_id}) "
                        "SET n.embedding = $vec",
                        {"id": atom["id"], "org_id": atom["org_id"], "vec": vec},
                    )
            print(
                f"  Embedded batch {i // BATCH + 1}/{(len(atoms) - 1) // BATCH + 1} "
                f"({len(batch)} atoms, {dims}d vectors)"
            )

    async with driver.session() as session:
        result = await session.run(
            "MATCH (n:Atom) WHERE n.embedding IS NOT NULL "
            "RETURN count(n) AS count"
        )
        row = await result.single()
        print(f"\nDone. {row['count']} atoms now have embeddings in Neo4j.")

    await driver.close()


if __name__ == "__main__":
    asyncio.run(main())
