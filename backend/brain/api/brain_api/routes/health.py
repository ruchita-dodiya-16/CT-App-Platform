"""Health + readiness."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from brain_api import __version__
from brain_api.config import get_settings
from brain_api.governance.audit import audit_writer
from brain_api.neo4j_client import neo4j_client
from brain_api.redis_client import redis_client
from brain_api.redpanda_client import redpanda_producer

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Liveness — process is up."""
    return {"status": "ok", "version": __version__}


@router.get("/ready")
async def ready() -> JSONResponse:
    """Readiness — all upstream deps reachable."""
    checks: dict[str, str] = {}
    statuses: list[bool] = []

    async def check_neo4j() -> None:
        try:
            client = await neo4j_client()
            await client.driver.verify_connectivity()
            checks["neo4j"] = "ok"
            statuses.append(True)
        except Exception as exc:
            checks["neo4j"] = f"fail: {exc}"
            statuses.append(False)

    async def check_apoc() -> None:
        """Verify APOC is installed — required for all PRS scorer Cypher queries."""
        try:
            client = await neo4j_client()
            async with client.driver.session() as session:
                result = await session.run("RETURN apoc.version() AS version")
                record = await result.single()
                version = (record["version"] if record else None) or "unknown"
            checks["apoc"] = f"ok: {version}"
            statuses.append(True)
        except Exception as exc:
            checks["apoc"] = f"fail: {exc}"
            statuses.append(False)

    async def check_redis() -> None:
        try:
            client = await redis_client()
            await client.client.ping()
            checks["redis"] = "ok"
            statuses.append(True)
        except Exception as exc:
            checks["redis"] = f"fail: {exc}"
            statuses.append(False)

    async def check_redpanda() -> None:
        try:
            producer = await redpanda_producer()
            assert producer._producer is not None  # noqa: SLF001
            # Cheapest health probe: list partitions for a known topic.
            partitions = await producer._producer.partitions_for("atoms.code")  # noqa: SLF001
            checks["redpanda"] = "ok" if partitions else "ok (no metadata)"
            statuses.append(True)
        except Exception as exc:
            checks["redpanda"] = f"fail: {exc}"
            statuses.append(False)

    async def check_readiness_data() -> None:
        """Warn if readiness_timeseries is empty — PRS endpoints return 404 with no data."""
        try:
            aw = await audit_writer()
            row = await aw.pool.fetchrow("SELECT COUNT(*) AS n FROM readiness_timeseries")
            n = int(row["n"]) if row else 0
            checks["readiness_data"] = f"ok: {n} rows" if n > 0 else "warn: readiness_timeseries is empty — seed data required for PRS demo"
        except Exception as exc:
            checks["readiness_data"] = f"unavailable: {exc}"

    await asyncio.gather(check_neo4j(), check_apoc(), check_redis(), check_redpanda(), check_readiness_data())

    settings = get_settings()
    prs_demo_flags = {
        "PRS_V2_ENABLED": settings.PRS_V2_ENABLED,
        "PRS_BROKER_ENABLED": settings.PRS_BROKER_ENABLED,
        "PRS_SURFACE_UI_ENABLED": settings.PRS_SURFACE_UI_ENABLED,
    }

    ok = all(statuses)
    return JSONResponse(
        {
            "status": "ok" if ok else "degraded",
            "checks": checks,
            "prs_flags": prs_demo_flags,
            "version": __version__,
        },
        status_code=200 if ok else 503,
    )
