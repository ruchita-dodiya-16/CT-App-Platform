"""Cron-driven generic puller. One Celery task fans out to all configured pull-mode connectors."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from extractors._framework.producer import producer
from extractors.generic.config_store import ConfigStore
from extractors.generic.jsonpath_mapper import map_records

log = logging.getLogger(__name__)


async def _fetch(url: str, headers: dict[str, str]) -> Any:
    async with httpx.AsyncClient(timeout=30.0, headers=headers) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        return resp.json() if "json" in ctype else resp.text


async def poll_one(config: dict[str, Any]) -> int:
    if config.get("transport") != "polling":
        return 0
    headers = config.get("headers") or {}
    payload = await _fetch(config["url"], headers)
    records = list(
        map_records(
            payload,
            list_expr=config.get("records_path", "$"),
            mapping=config.get("field_map", {}),
        )
    )
    topic = (
        f"raw.generic.staging.{config['config_id']}"
        if config.get("mode") == "dry_run"
        else "raw.generic"
    )
    for rec in records:
        rec.setdefault("source_system", f"generic:{config['config_id']}")
        rec.setdefault("config_id", config["config_id"])
        rec.setdefault("org_id", config["org_id"])
        rec.setdefault("kind", config.get("event_kind", "generic_event"))
        await producer.emit(topic=topic, key=config["org_id"], payload=rec)
    return len(records)


async def poll_all_async() -> int:
    store = ConfigStore()
    total = 0
    for cfg in await store.list_polling_configs():
        try:
            total += await poll_one(cfg)
        except Exception:
            log.exception(
                "generic.poll_failed", extra={"config_id": cfg.get("config_id")}
            )
    return total


def poll_all_sync() -> int:
    return asyncio.run(poll_all_async())
