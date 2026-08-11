"""Singleton clients shared across the assembler service.

We keep these here so each strategy is pure and easily testable; the service
wires them via FastAPI dependency injection.
"""

from __future__ import annotations

import asyncio

import httpx
import redis.asyncio as aioredis
from neo4j import AsyncDriver, AsyncGraphDatabase

from brain_assembler.config import Settings, get_settings


class Neo4j:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._driver: AsyncDriver | None = None

    async def start(self) -> None:
        self._driver = AsyncGraphDatabase.driver(
            self._settings.NEO4J_URI,
            auth=(self._settings.NEO4J_USER, self._settings.NEO4J_PASSWORD),
            max_connection_pool_size=self._settings.NEO4J_MAX_CONNECTION_POOL_SIZE,
        )
        await self._driver.verify_connectivity()

    @property
    def driver(self) -> AsyncDriver:
        if self._driver is None:
            raise RuntimeError("Neo4j not started")
        return self._driver

    async def read(
        self, cypher: str, params: dict[str, object] | None = None
    ) -> list[dict]:
        async with self.driver.session() as session:
            result = await session.run(cypher, params or {})
            return [dict(r) async for r in result]

    async def close(self) -> None:
        if self._driver:
            await self._driver.close()
            self._driver = None


class Redis:
    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._r: aioredis.Redis | None = None

    async def start(self) -> None:
        self._r = aioredis.from_url(
            self._settings.REDIS_URL, encoding="utf-8", decode_responses=True
        )
        await self._r.ping()

    @property
    def client(self) -> aioredis.Redis:
        if self._r is None:
            raise RuntimeError("Redis not started")
        return self._r

    async def close(self) -> None:
        if self._r:
            await self._r.close()
            self._r = None


class Embedder:
    """Thin httpx wrapper over the embedder service."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = httpx.AsyncClient(timeout=10.0)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        resp = await self._client.post(
            f"{self._settings.BRAIN_EMBEDDER_URL}/embed",
            json={"texts": texts},
        )
        resp.raise_for_status()
        return resp.json()["vectors"]

    async def close(self) -> None:
        await self._client.aclose()


class LiteLLM:
    """Thin httpx wrapper over the LiteLLM proxy (OpenAI-compatible)."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._client = httpx.AsyncClient(
            timeout=30.0,
            headers={"Authorization": f"Bearer {self._settings.LITELLM_MASTER_KEY}"},
        )

    async def complete(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        max_tokens: int = 1024,
        temperature: float = 0.2,
    ) -> str:
        resp = await self._client.post(
            f"{self._settings.LITELLM_BASE_URL}/chat/completions",
            json={
                "model": model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"]

    async def close(self) -> None:
        await self._client.aclose()


_neo: Neo4j | None = None
_red: Redis | None = None
_emb: Embedder | None = None
_llm: LiteLLM | None = None
_lock = asyncio.Lock()


async def neo4j() -> Neo4j:
    global _neo
    async with _lock:
        if _neo is None:
            n = Neo4j()
            await n.start()
            _neo = n
    return _neo


async def redis_() -> Redis:
    global _red
    async with _lock:
        if _red is None:
            r = Redis()
            await r.start()
            _red = r
    return _red


def embedder() -> Embedder:
    global _emb
    if _emb is None:
        _emb = Embedder()
    return _emb


def litellm() -> LiteLLM:
    global _llm
    if _llm is None:
        _llm = LiteLLM()
    return _llm


async def shutdown_all() -> None:
    if _neo:
        await _neo.close()
    if _red:
        await _red.close()
    if _emb:
        await _emb.close()
    if _llm:
        await _llm.close()
