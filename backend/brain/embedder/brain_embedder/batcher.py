"""Microbatcher — coalesces inflight `/embed` requests into one upstream call.

Window: BATCH_MAX_WAIT_MS. Cap: BATCH_MAX_SIZE. Returns vectors in original
request order via per-request futures.
"""

from __future__ import annotations

import asyncio
import logging
from typing import NamedTuple

from brain_embedder.backend import EmbeddingBackend
from brain_embedder.config import get_settings

log = logging.getLogger(__name__)


class _Pending(NamedTuple):
    text: str
    fut: asyncio.Future[list[float]]


class Microbatcher:
    def __init__(self, backend: EmbeddingBackend) -> None:
        self._backend = backend
        self._queue: list[_Pending] = []
        self._lock = asyncio.Lock()
        self._wakeup = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._closing = False
        self._s = get_settings()

    @property
    def backend(self) -> EmbeddingBackend:
        """Expose the underlying backend for callers that need to bypass
        microbatching (e.g. ``/rerank`` which submits one large batch
        synchronously to stay inside the assembler's 300ms budget).
        """
        return self._backend

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="embedder-microbatcher")

    async def aclose(self) -> None:
        self._closing = True
        self._wakeup.set()
        if self._task:
            await self._task
        await self._backend.aclose()

    async def submit(self, text: str) -> list[float]:
        fut: asyncio.Future[list[float]] = asyncio.get_event_loop().create_future()
        async with self._lock:
            self._queue.append(_Pending(text, fut))
            if len(self._queue) >= self._s.BATCH_MAX_SIZE:
                self._wakeup.set()
        return await fut

    async def _loop(self) -> None:
        wait_s = self._s.BATCH_MAX_WAIT_MS / 1000
        while not self._closing:
            try:
                await asyncio.wait_for(self._wakeup.wait(), timeout=wait_s)
            except asyncio.TimeoutError:
                pass
            self._wakeup.clear()
            async with self._lock:
                if not self._queue:
                    continue
                batch = self._queue[: self._s.BATCH_MAX_SIZE]
                self._queue = self._queue[self._s.BATCH_MAX_SIZE :]
            try:
                vectors = await self._backend.embed([p.text for p in batch])
            except Exception as exc:
                for p in batch:
                    if not p.fut.done():
                        p.fut.set_exception(exc)
                continue
            for p, v in zip(batch, vectors, strict=True):
                if not p.fut.done():
                    p.fut.set_result(v)
