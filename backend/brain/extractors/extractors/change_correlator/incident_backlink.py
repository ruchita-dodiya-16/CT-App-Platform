"""Incident back-link helper — wraps similarity_match for runtime events."""

from __future__ import annotations

from typing import Any

from extractors._framework.neo4j_writer import Neo4jWriter
from extractors.change_correlator.similarity_match import (
    find_recent_change_for_incident,
)


async def maybe_backlink_incident(
    *, writer: Neo4jWriter, org_id: int, incident_payload: dict[str, Any]
) -> tuple[str, float] | None:
    paths = list(incident_payload.get("affected_paths") or [])
    services = list(incident_payload.get("affected_services") or [])
    return await find_recent_change_for_incident(
        writer=writer,
        org_id=org_id,
        affected_paths=paths,
        affected_services=services,
    )
