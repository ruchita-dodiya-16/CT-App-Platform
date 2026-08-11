"""Thin async HTTP helper with retries + OTel."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import httpx

try:
    from opentelemetry import trace  # type: ignore[import-untyped]

    _tracer = trace.get_tracer("brain_sdk")
except Exception:  # pragma: no cover
    _tracer = None  # type: ignore[assignment]

from brain_sdk.errors import BrainHttpError, BrainRateLimitError, BrainTimeoutError

log = logging.getLogger(__name__)


class _AsyncTransport:
    def __init__(
        self,
        *,
        base_url: str,
        token: str | None,
        timeout_s: float,
        retries: int,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._headers: dict[str, str] = {"Accept": "application/json"}
        if token:
            self._headers["Authorization"] = f"Bearer {token}"
        self._timeout = timeout_s
        self._retries = retries
        self._client = httpx.AsyncClient(
            timeout=timeout_s, http2=True, headers=self._headers
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        url = f"{self._base_url}{path}"
        attempt = 0
        backoff = 0.25
        while True:
            attempt += 1
            try:
                if _tracer:
                    with _tracer.start_as_current_span(
                        f"brain_sdk.{method.lower()}.{path}"
                    ):
                        resp = await self._client.request(
                            method, url, json=json, params=dict(params or {})
                        )
                else:
                    resp = await self._client.request(
                        method, url, json=json, params=dict(params or {})
                    )
            except httpx.TimeoutException as exc:
                if attempt > self._retries:
                    raise BrainTimeoutError(str(exc)) from exc
                await asyncio.sleep(backoff)
                backoff *= 2
                continue
            if resp.status_code == 429:
                if attempt <= self._retries:
                    await asyncio.sleep(backoff)
                    backoff *= 2
                    continue
                raise BrainRateLimitError(
                    status=429, body=_safe_body(resp), message="rate-limited"
                )
            if resp.status_code >= 500 and attempt <= self._retries:
                await asyncio.sleep(backoff)
                backoff *= 2
                continue
            if resp.status_code >= 400:
                raise BrainHttpError(
                    status=resp.status_code,
                    body=_safe_body(resp),
                    message=f"{method} {path} -> {resp.status_code}",
                )
            return _safe_body(resp)


def _safe_body(resp: httpx.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return resp.text
