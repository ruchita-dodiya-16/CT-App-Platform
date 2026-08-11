"""Brain REST API entry point.

- HTTP/1.1 + gzip middleware (V1 §8d.2 #10; HTTP/2 done at the proxy)
- request-id propagation (V1 §code-quality)
- Prometheus /metrics
- structured logging
- health + readiness
- all routes mounted under /v1
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from brain_api import __version__
from brain_api.config import get_settings, prs_flags
from brain_api.governance.audit import audit_writer
from brain_api.logging_config import configure_logging, get_logger
from brain_api.metrics import (
    HTTP_REQUEST_LATENCY,
    HTTP_REQUESTS_TOTAL,
    render_metrics,
)
from brain_api.neo4j_client import neo4j_client
from brain_api.redis_client import redis_client
from brain_api.redpanda_client import redpanda_producer
from brain_api.routes import (
    admin_connectors,
    agent_actions,
    atoms,
    changes,
    compliance,
    context,
    decisions,
    feedback,
    health,
    ingest,
    prewarm,
    projects,
    provenance,
    query,
    readiness,
    readiness_analytics,
    review_queue,
    search,
    verify,
)
from brain_api.routes_v2 import include_v2_routers

_DEV_INGEST_HS256_SECRET = "dev_brain_ingest_jwt_secret_change_me"
_DEV_INGEST_SHARED_SECRET = "dev-shared-secret"


def _check_ingest_auth_config(settings, log) -> None:
    """Fail loudly at boot if the ingest auth secrets stayed at dev defaults.

    Misnamed env vars (e.g. BRAIN_INGEST_JWT_HS256_SECRET vs ..._CURRENT) used
    to leave brain-api silently using these dev defaults, causing every
    backend ingest call to 401. Surface that here so the next operator sees
    the real cause in the boot log instead of chasing per-request 401s.
    """
    if settings.BRAIN_INGEST_JWT_HS256_SECRET_CURRENT == _DEV_INGEST_HS256_SECRET:
        log.warning(
            "brain_api.ingest.dev_jwt_secret_in_use",
            hint=(
                "BRAIN_INGEST_JWT_HS256_SECRET_CURRENT (or BRAIN_INGEST_JWT_HS256_SECRET) "
                "is the dev default; backend service JWTs will be rejected with 401."
            ),
        )
    if settings.BRAIN_INGEST_SHARED_SECRET_CURRENT == _DEV_INGEST_SHARED_SECRET:
        log.warning(
            "brain_api.ingest.dev_shared_secret_in_use",
            hint=(
                "BRAIN_INGEST_SHARED_SECRET_CURRENT is the dev default; "
                "backend HMAC signatures will be rejected with 401."
            ),
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    prs_flags(settings)
    configure_logging(settings.BRAIN_API_LOG_LEVEL)
    log = get_logger("brain_api.app")
    log.info("brain_api.starting", version=__version__)
    _check_ingest_auth_config(settings, log)
    # Eagerly initialize singletons so first request is fast.
    await neo4j_client()
    await redpanda_producer()
    await redis_client()
    await audit_writer()
    log.info("brain_api.ready")
    yield
    log.info("brain_api.shutting_down")
    n = await neo4j_client()
    await n.close()
    rp = await redpanda_producer()
    await rp.close()
    rd = await redis_client()
    await rd.close()
    aw = await audit_writer()
    await aw.close()
    log.info("brain_api.stopped")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Context Brain API",
        version=__version__,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
    )

    app.add_middleware(GZipMiddleware, minimum_size=settings.BRAIN_API_GZIP_MIN_SIZE)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = request.headers.get(settings.BRAIN_API_REQUEST_ID_HEADER) or str(uuid.uuid4())
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        status_code = 500
        route = request.url.path
        try:
            response: Response = await call_next(request)
            status_code = response.status_code
        except Exception as exc:
            log = get_logger(__name__)
            log.exception("brain_api.unhandled", error=str(exc), route=route)
            response = JSONResponse(
                {"detail": "internal server error", "request_id": request_id},
                status_code=500,
            )
        finally:
            elapsed = time.perf_counter() - start
            HTTP_REQUEST_LATENCY.labels(method=request.method, route=route, status=str(status_code)).observe(elapsed)
            HTTP_REQUESTS_TOTAL.labels(method=request.method, route=route, status=str(status_code)).inc()
            response.headers[settings.BRAIN_API_REQUEST_ID_HEADER] = request_id
        return response

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        body, ctype = render_metrics()
        return PlainTextResponse(content=body.decode("utf-8"), media_type=ctype)

    # Routes
    app.include_router(health.router)
    app.include_router(ingest.router, prefix="/v1")
    app.include_router(atoms.router, prefix="/v1")
    app.include_router(query.router, prefix="/v1")
    app.include_router(search.router, prefix="/v1")
    app.include_router(context.router, prefix="/v1")
    app.include_router(changes.router, prefix="/v1")
    app.include_router(projects.router, prefix="/v1")
    app.include_router(readiness.router)
    app.include_router(readiness_analytics.router)
    app.include_router(decisions.router, prefix="/v1")
    app.include_router(agent_actions.router, prefix="/v1")
    app.include_router(verify.router, prefix="/v1")
    app.include_router(feedback.router, prefix="/v1")
    app.include_router(prewarm.router, prefix="/v1")
    app.include_router(review_queue.router, prefix="/v1")
    app.include_router(admin_connectors.router, prefix="/v1")
    app.include_router(provenance.router, prefix="/v1")
    app.include_router(compliance.router, prefix="/v1")
    include_v2_routers(app, settings)

    return app


app = create_app()
