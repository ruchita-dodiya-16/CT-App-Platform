"""Embedder backends — pluggable. All return dim=1024 vectors."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import struct
from abc import ABC, abstractmethod
from collections.abc import Sequence

import httpx

from brain_embedder.config import get_settings

log = logging.getLogger(__name__)


class EmbeddingBackend(ABC):
    @abstractmethod
    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Return one vector per text (in order)."""

    async def aclose(self) -> None:
        return None


class VoyageBackend(EmbeddingBackend):
    def __init__(self) -> None:
        self.s = get_settings()
        self._client = httpx.AsyncClient(timeout=self.s.REQUEST_TIMEOUT_S, http2=True)
        self._sem = asyncio.Semaphore(self.s.POOL_SIZE)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._sem:
            resp = await self._client.post(
                self.s.VOYAGE_API_BASE,
                headers={
                    "Authorization": f"Bearer {self.s.VOYAGE_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "input": list(texts),
                    "model": self.s.MODEL,
                    "input_type": "document",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return [d["embedding"] for d in data["data"]]

    async def aclose(self) -> None:
        await self._client.aclose()


class VLLMBackend(EmbeddingBackend):
    def __init__(self) -> None:
        self.s = get_settings()
        self._client = httpx.AsyncClient(timeout=self.s.REQUEST_TIMEOUT_S, http2=True)
        self._sem = asyncio.Semaphore(self.s.POOL_SIZE)

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        async with self._sem:
            resp = await self._client.post(
                self.s.VLLM_URL,
                headers={
                    "Authorization": f"Bearer {self.s.VLLM_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={"input": list(texts), "model": self.s.MODEL},
            )
            resp.raise_for_status()
            data = resp.json()
            return [d["embedding"] for d in data["data"]]

    async def aclose(self) -> None:
        await self._client.aclose()


class StubBackend(EmbeddingBackend):
    """Deterministic fake embedder — used in tests and during cold-start."""

    def __init__(self) -> None:
        self.s = get_settings()

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        dim = self.s.DIMENSIONS
        for t in texts:
            digest = hashlib.sha256(t.encode("utf-8")).digest()
            seed = struct.unpack(">Q", digest[:8])[0]
            rng = []
            for i in range(dim):
                seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
                rng.append(((seed % 2000) - 1000) / 1000.0)
            # L2-normalize.
            norm = sum(v * v for v in rng) ** 0.5 or 1.0
            out.append([v / norm for v in rng])
        return out


def make_backend() -> EmbeddingBackend:
    s = get_settings()
    if s.PROVIDER == "voyage" and s.VOYAGE_API_KEY:
        return VoyageBackend()
    if s.PROVIDER == "vllm":
        return VLLMBackend()
    log.warning(
        "embedder.using_stub_backend", extra={"reason": "no_api_key_or_provider"}
    )
    return StubBackend()
