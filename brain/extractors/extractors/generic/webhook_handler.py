"""Inbound webhook handler for generic connectors.

Mounted on the brain-api as `/v1/brain/ingest/{config_id}`. We look the config
up by id, validate inbound payload against the YAML's `payload_schema`, map
records, and emit raw events to either:
  * `raw.generic.staging.<config_id>`  (dry-run)
  * `raw.generic`                       (live)
"""

from __future__ import annotations

import logging
from typing import Any

from extractors._framework.producer import producer
from extractors.generic.config_store import ConfigStore
from extractors.generic.jsonpath_mapper import map_records
from extractors.generic.schema_validator import validate_or_raise

log = logging.getLogger(__name__)


async def ingest(config_id: str, *, payload: Any, org_id: int) -> dict[str, Any]:
    config = await ConfigStore().load(config_id, org_id=org_id)
    validate_or_raise(config)
    records = list(
        map_records(
            payload,
            list_expr=config.get("records_path", "$"),
            mapping=config.get("field_map", {}),
        )
    )
    topic = (
        f"raw.generic.staging.{config_id}"
        if config.get("mode") == "dry_run"
        else "raw.generic"
    )
    for rec in records:
        rec.setdefault("source_system", f"generic:{config_id}")
        rec.setdefault("config_id", config_id)
        rec.setdefault("org_id", org_id)
        rec.setdefault("kind", config.get("event_kind", "generic_event"))
        await producer.emit(topic=topic, key=org_id, payload=rec)
    return {"accepted": len(records), "topic": topic, "config_id": config_id}
