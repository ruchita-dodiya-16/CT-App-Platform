"""FastAPI app for brain-embedder."""

from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field
from starlette.responses import Response

from brain_embedder.backend import make_backend
from brain_embedder.batcher import Microbatcher
from brain_embedder.config import get_settings

logging.basicConfig(level=get_settings().BRAIN_LOG_LEVEL)

EMBED_LAT = Histogram(
    "brain_embed_seconds",
    "Per-request embed latency",
    buckets=(0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0),
)
EMBED_REQS = Counter("brain_embed_requests_total", "Embed requests", ["status"])

_state: dict[str, Microbatcher | None] = {"batcher": None}


class EmbedRequest(BaseModel):
    text: str | None = Field(default=None, max_length=8192)
    texts: list[str] | None = Field(default=None, max_length=64)
    org_id: int | None = None


class EmbedResponse(BaseModel):
    vectors: list[list[float]]
    model: str
    dimensions: int


@asynccontextmanager
async def lifespan(app: FastAPI):
    backend = make_backend()
    batcher = Microbatcher(backend)
    batcher.start()
    _state["batcher"] = batcher
    try:
        yield
    finally:
        await batcher.aclose()
        _state["batcher"] = None


app = FastAPI(title="brain-embedder", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> dict[str, str]:
    return {"status": "ready" if _state["batcher"] else "starting"}


@app.get("/metrics")
async def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/embed", response_model=EmbedResponse)
async def embed(req: EmbedRequest) -> EmbedResponse:
    s = get_settings()
    batcher = _state["batcher"]
    if batcher is None:
        raise HTTPException(503, "embedder not ready")
    inputs = [req.text] if req.text is not None else (req.texts or [])
    if not inputs:
        EMBED_REQS.labels("400").inc()
        raise HTTPException(400, "must supply `text` or `texts`")
    t0 = time.perf_counter()
    try:
        vectors = []
        for t in inputs:
            v = await batcher.submit(t)
            vectors.append(v)
        EMBED_REQS.labels("200").inc()
        return EmbedResponse(vectors=vectors, model=s.MODEL, dimensions=s.DIMENSIONS)
    except Exception as exc:
        EMBED_REQS.labels("500").inc()
        raise HTTPException(500, str(exc)) from exc
    finally:
        EMBED_LAT.observe(time.perf_counter() - t0)
