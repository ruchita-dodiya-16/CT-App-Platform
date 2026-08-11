"""FastAPI entry point for the assembler."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import structlog
from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import PlainTextResponse
from prometheus_client import generate_latest

from brain_assembler import __version__
from brain_assembler.cache.hotpath import clamp_ttl, get_cache
from brain_assembler.clients import neo4j as get_neo4j
from brain_assembler.clients import redis_ as get_redis
from brain_assembler.clients import shutdown_all
from brain_assembler.config import get_settings
from brain_assembler.strategies import REGISTRY
from brain_assembler.types import AssembleRequest, ContextBundle


def _log() -> structlog.stdlib.BoundLogger:
    return structlog.get_logger("brain_assembler")


async def build_for_strategy(req: AssembleRequest) -> ContextBundle:
    builder = REGISTRY.get(req.strategy)
    if builder is None:
        raise HTTPException(400, f"unknown strategy: {req.strategy}")
    bundle = await builder(req)
    return bundle


def _get_strategy_timeout_ms(strategy: str) -> int:
    s = get_settings()
    return {
        "pr_review": s.BRAIN_ASSEMBLER_PR_TIMEOUT_MS,
        "ide_guidance": s.BRAIN_ASSEMBLER_IDE_TIMEOUT_MS,
        "governance": s.BRAIN_ASSEMBLER_GOV_TIMEOUT_MS,
        "change_view": s.BRAIN_ASSEMBLER_CHANGE_VIEW_TIMEOUT_MS,
        "agent_verify": s.BRAIN_ASSEMBLER_VERIFY_TIMEOUT_MS,
        "slack_qa": s.BRAIN_ASSEMBLER_SLACK_QA_TIMEOUT_MS,
        "compliance_evidence": s.BRAIN_ASSEMBLER_COMPLIANCE_TIMEOUT_MS,
    }.get(strategy, 1000)


@asynccontextmanager
async def lifespan(app: FastAPI):
    import logging

    settings = get_settings()
    logging.basicConfig(level=settings.BRAIN_LOG_LEVEL)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.stdlib.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
    )
    await get_neo4j()
    await get_redis()
    _log().info("brain_assembler.ready", version=__version__)
    yield
    await shutdown_all()


app = FastAPI(title="Brain Context Assembler", version=__version__, lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@app.get("/ready")
async def ready() -> dict[str, Any]:
    try:
        n = await get_neo4j()
        await n.driver.verify_connectivity()
    except Exception as exc:
        return {"status": "degraded", "error": str(exc)}
    return {"status": "ok"}


@app.get("/metrics", include_in_schema=False)
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest().decode("utf-8"))


@app.post("/assemble")
async def assemble(req: AssembleRequest) -> dict[str, Any]:
    """Single entry point. Strategy + cache + single-flight."""
    if req.strategy == "compliance_evidence" and req.inputs.get("kind") == "nl_answer":
        bundle = await build_for_strategy(req)
        result = bundle.model_dump()
        result["cache_hit"] = False
        return result

    cache = get_cache()
    timeout_ms = _get_strategy_timeout_ms(req.strategy)
    ttl = clamp_ttl(timeout_ms)
    key = cache.make_key(org_id=req.org_id, strategy=req.strategy, inputs=req.inputs)

    async def _build() -> dict[str, Any]:
        bundle = await build_for_strategy(req)
        return bundle.model_dump()

    try:
        result, cache_hit = await asyncio.wait_for(
            cache.single_flight(key, _build, ttl_s=ttl, strategy=req.strategy),
            timeout=(timeout_ms * 2) / 1000.0,  # absolute upper bound
        )
        result["cache_hit"] = cache_hit
        return result
    except asyncio.TimeoutError as exc:
        raise HTTPException(504, "assembler hard-timeout") from exc
