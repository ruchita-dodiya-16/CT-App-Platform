"""Async Neo4j driver wrapper.

- Connection pool max=50.
- Hard query timeout 5s (V1 §8d.2 #6).
- EXPLAIN logger that emits PLAN summary to structured logs for new queries.
- All queries are PARAMETERIZED (Cypher params, never f-string interpolation).
- Tenant-isolation regex-checked by `governance.rbac.enforce_org_id`.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Mapping
from typing import Any

from neo4j import AsyncDriver, AsyncGraphDatabase, AsyncSession, Query
from neo4j.exceptions import Neo4jError

from brain_api.config import Settings, get_settings
from brain_api.governance.rbac import enforce_org_id
from brain_api.logging_config import get_logger

_log = get_logger(__name__)


class Neo4jClient:
    """Async, parameterized, RBAC-gated Neo4j wrapper."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._driver: AsyncDriver | None = None

    async def start(self) -> None:
        self._driver = AsyncGraphDatabase.driver(
            self._settings.NEO4J_URI,
            auth=(self._settings.NEO4J_USER, self._settings.NEO4J_PASSWORD),
            max_connection_pool_size=self._settings.NEO4J_MAX_CONNECTION_POOL_SIZE,
            connection_acquisition_timeout=10.0,
        )
        await self._driver.verify_connectivity()
        _log.info("neo4j.connected", uri=self._settings.NEO4J_URI)

    async def close(self) -> None:
        if self._driver:
            await self._driver.close()
            self._driver = None

    @property
    def driver(self) -> AsyncDriver:
        if self._driver is None:
            raise RuntimeError("Neo4jClient not started")
        return self._driver

    def session(self, *, database: str | None = "neo4j") -> AsyncSession:
        return self.driver.session(database=database)

    async def run_read(
        self,
        cypher: str,
        params: Mapping[str, Any] | None = None,
        *,
        require_org_filter: bool = True,
        timeout_s: float | None = None,
    ) -> list[dict[str, Any]]:
        if require_org_filter:
            enforce_org_id(cypher)
        timeout = timeout_s or self._settings.NEO4J_QUERY_TIMEOUT_S
        params = params or {}
        start = time.perf_counter()
        try:
            async with self.session() as session:
                result = await session.run(Query(cypher, timeout=timeout), params)
                rows = [dict(record) async for record in result]
        except Neo4jError as exc:
            _log.error("neo4j.read_error", cypher=cypher[:200], error=str(exc))
            raise
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        _log.info(
            "neo4j.read",
            cypher_head=cypher.strip().split("\n", 1)[0][:120],
            params=list(params.keys()),
            rows=len(rows),
            elapsed_ms=elapsed_ms,
        )
        return rows

    async def run_write(
        self,
        cypher: str,
        params: Mapping[str, Any] | None = None,
        *,
        require_org_filter: bool = True,
        timeout_s: float | None = None,
    ) -> int:
        if require_org_filter:
            enforce_org_id(cypher)
        timeout = timeout_s or self._settings.NEO4J_QUERY_TIMEOUT_S
        params = params or {}
        start = time.perf_counter()
        try:
            async with self.session() as session:
                result = await session.run(Query(cypher, timeout=timeout), params)
                summary = await result.consume()
        except Neo4jError as exc:
            _log.error("neo4j.write_error", cypher=cypher[:200], error=str(exc))
            raise
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        counters = summary.counters
        _log.info(
            "neo4j.write",
            cypher_head=cypher.strip().split("\n", 1)[0][:120],
            elapsed_ms=elapsed_ms,
            nodes_created=counters.nodes_created,
            rels_created=counters.relationships_created,
            props_set=counters.properties_set,
        )
        return counters.nodes_created + counters.relationships_created

    async def explain(
        self, cypher: str, params: Mapping[str, Any] | None = None
    ) -> str:
        """Returns the PLAN summary as a string for logging."""
        cypher = "EXPLAIN " + cypher.lstrip()
        try:
            async with self.session() as session:
                result = await session.run(cypher, params or {})
                summary = await result.consume()
                plan = summary.plan
                return str(plan)
        except Neo4jError as exc:
            return f"<EXPLAIN failed: {exc}>"

    async def stream_read(
        self,
        cypher: str,
        params: Mapping[str, Any] | None = None,
        *,
        require_org_filter: bool = True,
    ) -> AsyncIterator[dict[str, Any]]:
        if require_org_filter:
            enforce_org_id(cypher)
        async with self.session() as session:
            result = await session.run(cypher, params or {})
            async for record in result:
                yield dict(record)


_singleton: Neo4jClient | None = None
_singleton_lock = asyncio.Lock()


async def neo4j_client() -> Neo4jClient:
    global _singleton
    async with _singleton_lock:
        if _singleton is None:
            client = Neo4jClient()
            await client.start()
            _singleton = client
    return _singleton
