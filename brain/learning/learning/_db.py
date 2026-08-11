"""Shared Postgres + Neo4j connections for learning workers.

Each Celery task calls asyncio.run() which creates a new event loop.
We track the current loop id so cached singletons are discarded when
the loop changes (prevents "bound to a different event loop" errors).
"""

from __future__ import annotations

import asyncio

import asyncpg
from neo4j import AsyncDriver, AsyncGraphDatabase

from learning.config import get_settings

_PG_POOL: asyncpg.Pool | None = None
_NEO_DRIVER: AsyncDriver | None = None
_BOUND_LOOP_ID: int | None = None


def _check_loop() -> None:
    """Discard cached clients if the running event loop changed."""
    global _PG_POOL, _NEO_DRIVER, _BOUND_LOOP_ID
    loop_id = id(asyncio.get_running_loop())
    if _BOUND_LOOP_ID is not None and _BOUND_LOOP_ID != loop_id:
        _PG_POOL = None
        _NEO_DRIVER = None
    _BOUND_LOOP_ID = loop_id


async def pg() -> asyncpg.Pool:
    global _PG_POOL
    _check_loop()
    if _PG_POOL is None:
        s = get_settings()
        _PG_POOL = await asyncpg.create_pool(
            s.POSTGRES_BRAIN_DSN, min_size=1, max_size=4
        )
    return _PG_POOL


async def neo() -> AsyncDriver:
    global _NEO_DRIVER
    _check_loop()
    if _NEO_DRIVER is None:
        s = get_settings()
        _NEO_DRIVER = AsyncGraphDatabase.driver(
            s.NEO4J_URI,
            auth=(s.NEO4J_USER, s.NEO4J_PASSWORD),
            max_connection_pool_size=10,
        )
        await _NEO_DRIVER.verify_connectivity()
    return _NEO_DRIVER


async def close_all() -> None:
    global _PG_POOL, _NEO_DRIVER
    if _PG_POOL:
        await _PG_POOL.close()
        _PG_POOL = None
    if _NEO_DRIVER:
        await _NEO_DRIVER.close()
        _NEO_DRIVER = None
