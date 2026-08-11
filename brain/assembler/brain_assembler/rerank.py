"""bge-reranker-v2-m3 client with batching across concurrent calls.

Batches up to BRAIN_RERANKER_BATCH docs across multiple concurrent calls
within a BRAIN_RERANKER_BATCH_WINDOW_MS window. Single HTTP call; results
demuxed back to each caller. V1 §8d.2 #8.

For air-gapped customers, the reranker is a separate service; we POST to
`{embedder_url}/rerank` (the embedder service hosts both endpoints).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

import httpx

from brain_assembler.config import get_settings


@dataclass
class _Pending:
    query: str
    docs: list[str]
    fut: asyncio.Future[list[float]]


class Reranker:
    def __init__(self) -> None:
        self._settings = get_settings()
        self._client = httpx.AsyncClient(timeout=10.0)
        self._queue: list[_Pending] = []
        self._lock = asyncio.Lock()
        self._flusher: asyncio.Task[None] | None = None

    async def rerank(self, *, query: str, docs: list[str]) -> list[float]:
        if not docs:
            return []
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[list[float]] = loop.create_future()
        async with self._lock:
            self._queue.append(_Pending(query=query, docs=docs, fut=fut))
            if self._flusher is None or self._flusher.done():
                self._flusher = loop.create_task(self._flush_after_window())
        return await fut

    async def _flush_after_window(self) -> None:
        await asyncio.sleep(self._settings.BRAIN_RERANKER_BATCH_WINDOW_MS / 1000.0)
        async with self._lock:
            pending = self._queue
            self._queue = []

        # Hard cap on docs per HTTP call.
        cap = self._settings.BRAIN_RERANKER_BATCH
        # We naively call once per pending entry up to the cap; this gives us
        # batching across concurrent calls when the embedder service supports
        # multi-query batching, which our embedder does.
        try:
            payload = {
                "queries": [
                    {"query": p.query, "documents": p.docs[:cap]} for p in pending
                ]
            }
            resp = await self._client.post(
                f"{self._settings.BRAIN_EMBEDDER_URL}/rerank", json=payload
            )
            resp.raise_for_status()
            scored = resp.json()["scores"]  # list of list[float], aligned to queries
        except Exception:
            # Degrade: return zero scores so downstream still works.
            scored = [[0.0 for _ in p.docs] for p in pending]

        for p, s in zip(pending, scored, strict=False):
            if not p.fut.done():
                p.fut.set_result(s + [0.0] * max(0, len(p.docs) - len(s)))


_singleton: Reranker | None = None


def reranker() -> Reranker:
    global _singleton
    if _singleton is None:
        _singleton = Reranker()
    return _singleton


def now_ms() -> int:
    return int(time.time() * 1000)
