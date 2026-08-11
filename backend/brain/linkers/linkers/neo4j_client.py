"""Async Neo4j driver shared across linkers."""

from __future__ import annotations

import asyncio
from typing import Any

from neo4j import AsyncDriver, AsyncGraphDatabase

from linkers.config import get_settings


class Neo4j:
    _driver: AsyncDriver | None = None
    _lock = asyncio.Lock()

    async def driver(self) -> AsyncDriver:
        async with Neo4j._lock:
            if Neo4j._driver is None:
                s = get_settings()
                Neo4j._driver = AsyncGraphDatabase.driver(
                    s.NEO4J_URI,
                    auth=(s.NEO4J_USER, s.NEO4J_PASSWORD),
                    max_connection_pool_size=30,
                )
                await Neo4j._driver.verify_connectivity()
            return Neo4j._driver

    async def run(
        self, cypher: str, params: dict[str, Any] | None = None
    ) -> list[dict[str, Any]]:
        driver = await self.driver()
        async with driver.session() as session:
            result = await session.run(cypher, params or {})
            return [dict(record) async for record in result]

    async def write(self, cypher: str, params: dict[str, Any] | None = None) -> int:
        driver = await self.driver()
        async with driver.session() as session:
            result = await session.run(cypher, params or {})
            summary = await result.consume()
            return (
                summary.counters.relationships_created
                + summary.counters.relationships_deleted
            )

    async def close(self) -> None:
        if Neo4j._driver:
            await Neo4j._driver.close()
            Neo4j._driver = None


neo = Neo4j()
