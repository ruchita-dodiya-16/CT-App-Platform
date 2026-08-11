"""Lightweight LLM client for extractors — httpx POST to LiteLLM proxy."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import structlog

from extractors._framework.config import get_settings

_log = structlog.get_logger("brain_extractors.llm_client")

_LLM_TIMEOUT = 8.0


class ExtractorLLM:
    """Thin async httpx wrapper over the LiteLLM proxy (OpenAI-compatible)."""

    def __init__(self) -> None:
        settings = get_settings()
        self._base_url = settings.LITELLM_BASE_URL
        self._model = settings.LITELLM_EXTRACTOR_MODEL
        self._client = httpx.AsyncClient(
            timeout=_LLM_TIMEOUT,
            headers={"Authorization": f"Bearer {settings.LITELLM_MASTER_KEY}"},
        )

    async def complete(
        self,
        *,
        messages: list[dict[str, str]],
        max_tokens: int = 512,
        temperature: float = 0.0,
        model: str | None = None,
    ) -> str:
        resp = await self._client.post(
            f"{self._base_url}/chat/completions",
            json={
                "model": model or self._model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data["choices"][0]["message"]["content"]

    async def close(self) -> None:
        await self._client.aclose()


_instance: ExtractorLLM | None = None
_lock = asyncio.Lock()


async def get_llm() -> ExtractorLLM:
    global _instance
    if _instance is None:
        async with _lock:
            if _instance is None:
                _instance = ExtractorLLM()
    return _instance
