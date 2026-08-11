"""Shared helpers for external polling extractors."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

import httpx

from extractors._framework.base import (
    ExtractorContext,
    ExtractorResult,
    PollingExtractor,
)
from extractors._framework.cache import cache_payload, read_latest_cached
from extractors.external import SYSTEM_ORG_ID

log = logging.getLogger(__name__)


def now_iso() -> str:
    return datetime.now(UTC).isoformat()


async def fetch_with_retries(
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    timeout_s: float = 30.0,
    max_attempts: int = 3,
    feed_name: str = "external",
) -> Any:
    """GET with exp backoff on 429/5xx; falls back to MinIO cache on persistent failure."""
    headers = dict(headers or {})
    headers.setdefault("User-Agent", "brain-extractor/1.0")
    async with httpx.AsyncClient(
        timeout=timeout_s, headers=headers
    ) as client:
        for attempt in range(max_attempts):
            try:
                resp = await client.get(url)
                if resp.status_code in (429, 502, 503, 504):
                    backoff = 2 ** (attempt + 1)
                    log.warning(
                        "external_feed_backoff",
                        extra={
                            "feed": feed_name,
                            "status": resp.status_code,
                            "sleep_s": backoff,
                        },
                    )
                    await asyncio.sleep(backoff)
                    continue
                resp.raise_for_status()
                ctype = resp.headers.get("content-type", "")
                payload = resp.json() if "json" in ctype else resp.text
                # Cache payload for cold-start / outage warmth.
                try:
                    cache_payload(feed=feed_name, payload=payload)
                except Exception:
                    log.warning("external_feed_cache_failed", extra={"feed": feed_name})
                return payload
            except httpx.TimeoutException:
                await asyncio.sleep(2 ** (attempt + 1))
    cached = read_latest_cached(feed=feed_name)
    if cached is None:
        raise RuntimeError(f"external feed {feed_name} unavailable; no cache")
    log.warning("external_feed_serving_cache", extra={"feed": feed_name})
    return (
        json.loads(cached)
        if cached.startswith(b"{") or cached.startswith(b"[")
        else cached.decode()
    )


class ExternalFeedExtractor(PollingExtractor):
    """Common shape: fetch URL, map records → atoms."""

    feed_url: str = ""
    feed_headers: dict[str, str] = {}
    feed_atom_type: str = "external_intel"
    pii_allowlist = ("title", "summary", "id", "source")

    async def fetch(self) -> Any:
        return await fetch_with_retries(
            self.feed_url, headers=self.feed_headers, feed_name=self.name
        )

    async def map_records(self, payload: Any) -> Iterable[dict[str, Any]]:
        """Override: yield raw event dicts from the upstream payload."""
        return []

    async def poll(self) -> AsyncIterable[Mapping[str, Any]]:  # type: ignore[override]
        payload = await self.fetch()
        records = await self.map_records(payload)
        for rec in records:
            yield rec

    async def parse(
        self, raw: Mapping[str, Any], ctx: ExtractorContext
    ) -> ExtractorResult:
        """``map_records`` already returns full atom dicts (see ``base_external_atom``).

        The framework's ``handle()`` requires ``parse()``; for external feeds we
        simply pass the record through as the atom to write.
        """
        result = ExtractorResult()
        if isinstance(raw, Mapping):
            result.atoms.append(dict(raw))
        return result


def base_external_atom(
    *,
    atom_id: str,
    atom_type: str,
    source: str,
    payload: dict[str, Any],
    confidence: float,
    evidence: str | None = None,
    org_id: int = SYSTEM_ORG_ID,
) -> dict[str, Any]:
    return {
        "id": atom_id,
        "org_id": org_id,
        "type": atom_type,
        "schema_version": "atom.v1",
        "source_system": source,
        "detection_method": "external_feed",
        "confidence": confidence,
        "change_id": None,
        "change_id_confidence": 0.0,
        "event_time": now_iso(),
        "evidence": (evidence or "")[:512] if evidence else None,
        "payload": payload,
    }


def run_celery_async(extractor_cls: type[ExternalFeedExtractor]) -> int:
    """Helper used by every external/<name>/tasks.py — spins one async poll."""
    extractor = extractor_cls()
    return asyncio.run(extractor.run_one(default_org_id=SYSTEM_ORG_ID))
