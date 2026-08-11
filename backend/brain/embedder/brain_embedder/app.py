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


class RerankQuery(BaseModel):
    """One (query, documents) pair to score.

    The assembler batches multiple of these into a single HTTP call so
    we mirror that shape exactly to keep wire compatibility with the
    existing brain_assembler.rerank client. ``documents`` is capped to
    keep the request well within FastAPI's default size limits.
    """

    query: str = Field(..., max_length=4096)
    documents: list[str] = Field(default_factory=list, max_length=128)


class RerankRequest(BaseModel):
    queries: list[RerankQuery] = Field(default_factory=list, max_length=32)


class RerankResponse(BaseModel):
    """``scores[i]`` is the per-document relevance for ``queries[i]``.

    Scores are cosine similarity in ``[-1, 1]`` (the same model we use
    for retrieval embeddings). A dedicated cross-encoder like
    ``bge-reranker-v2-m3`` would be more accurate, but cosine on the
    same embeddings is dramatically better than the previous
    "zero scores everywhere" fallback the assembler hit when this
    endpoint returned 404.
    """

    scores: list[list[float]]
    model: str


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


def _cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity between two equal-length float vectors.

    Returns ``0.0`` if either vector is empty or has zero magnitude;
    the assembler treats every score independently so a single bad
    pair never poisons the batch.
    """
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b, strict=False):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 0.0 or nb <= 0.0:
        return 0.0
    return dot / (na ** 0.5 * nb ** 0.5)


@app.post("/rerank", response_model=RerankResponse)
async def rerank(req: RerankRequest) -> RerankResponse:
    """Score (query, document) pairs by cosine similarity.

    The ``brain_assembler.rerank`` client expects this exact shape
    (``{"queries": [{"query": …, "documents": [...]}]}`` →
    ``{"scores": [[float, …], …]}``). Implementing it here — rather
    than running a dedicated cross-encoder — means the assembler stops
    getting 404s and the ``degraded`` flag stops tripping on every
    bundle. Scores are real cosine similarities, so the post-rerank
    sort is meaningfully better ordered than the random tie-break the
    zero-scores fallback produced.

    Performance note: the assembler grants this endpoint a hard 300 ms
    budget. Routing each (query, doc) pair through the per-item
    microbatcher easily exceeds that for the typical 100-doc batch, so
    we bypass the batcher and call the embedding backend directly with
    one combined list of texts. That makes a 100-doc rerank a single
    backend embed call instead of 101 microbatched submissions.
    """

    s = get_settings()
    batcher = _state["batcher"]
    if batcher is None:
        raise HTTPException(503, "embedder not ready")
    if not req.queries:
        return RerankResponse(scores=[], model=s.MODEL)

    # Build the flat input list (query0, doc0_0, doc0_1, …, query1, doc1_0, …)
    # along with the offsets we'll need to slice the embeddings back into
    # per-query result arrays.
    flat_inputs: list[str] = []
    offsets: list[tuple[int, int]] = []  # (query_index_in_flat, doc_count)
    for q in req.queries:
        offsets.append((len(flat_inputs), len(q.documents)))
        flat_inputs.append(q.query)
        flat_inputs.extend(q.documents)

    if not flat_inputs:
        return RerankResponse(scores=[[] for _ in req.queries], model=s.MODEL)

    vectors = await batcher.backend.embed(flat_inputs)

    all_scores: list[list[float]] = []
    for q_idx, doc_count in offsets:
        if doc_count == 0:
            all_scores.append([])
            continue
        q_vec = vectors[q_idx]
        all_scores.append(
            [_cosine(q_vec, vectors[q_idx + 1 + d]) for d in range(doc_count)]
        )
    return RerankResponse(scores=all_scores, model=s.MODEL)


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
