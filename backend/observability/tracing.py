"""
OpenTelemetry / Logfire tracing setup.

Supports two backends via OBSERVABILITY_BACKEND env var:
  - "logfire" (default): Pydantic Logfire SDK — sends traces directly to
    Logfire cloud. No extra service required.
  - "otel": raw OTEL SDK with ConsoleSpanExporter — prints spans to
    container stdout. Used as a local dev / offline fallback only.
    No collector service, no external dependency.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from core.config import get_settings

if TYPE_CHECKING:
    from opentelemetry.trace import Tracer

logger = logging.getLogger(__name__)

_tracer: Tracer | None = None
_initialized = False


def setup_tracing(service_name: str) -> None:
    global _tracer, _initialized
    if _initialized:
        return
    _initialized = True

    settings = get_settings()
    backend = settings.OBSERVABILITY_BACKEND

    if backend == "logfire":
        _setup_logfire(service_name)
    elif backend == "otel":
        _setup_otel(service_name)
    else:
        logger.warning("Unknown OBSERVABILITY_BACKEND=%s, skipping tracing setup", backend)


def _setup_logfire(service_name: str) -> None:
    global _tracer
    try:
        import logfire

        logfire.configure(
            service_name=service_name,
            send_to_logfire=bool(get_settings().LOGFIRE_TOKEN),
        )
        logfire.instrument_httpx()
        logfire.instrument_celery()
        logfire.instrument_sqlalchemy()

        # Auto-detect and enable all available LLM provider instrumentations.
        _logfire_ai_instruments = [
            "instrument_anthropic",
            "instrument_openai",
            "instrument_langchain",
            "instrument_google_genai",
        ]
        for fn_name in _logfire_ai_instruments:
            fn = getattr(logfire, fn_name, None)
            if fn is not None:
                try:
                    fn()
                    logger.info("Logfire %s enabled", fn_name)
                except Exception:
                    pass

        # LangGraph emits OTEL spans natively; registering the global
        # tracer provider above is sufficient for LangGraph capture.

        from opentelemetry import trace

        _tracer = trace.get_tracer(service_name)
        logger.info("Logfire tracing initialized for %s", service_name)
    except ImportError:
        logger.warning("logfire not installed, skipping Logfire tracing")
    except Exception as exc:
        logger.warning("Failed to initialize Logfire tracing: %s", exc)


def _setup_otel(service_name: str) -> None:
    """Raw OTEL SDK backend — two sub-modes, chosen automatically:

    Collector mode  (OTEL_EXPORTER_OTLP_ENDPOINT is set):
        Sends spans via gRPC/OTLP to the configured endpoint.
        Intended for use with docker-compose.otel.yml (on-demand local
        collector) or any external OTLP-compatible backend.

    Console mode  (OTEL_EXPORTER_OTLP_ENDPOINT is empty / unset):
        Prints spans to container stdout via ConsoleSpanExporter.
        Zero external dependencies — the default dev fallback.

    Set OBSERVABILITY_BACKEND=otel to activate either sub-mode.
    """
    import os

    global _tracer
    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider

        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)

        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
        if endpoint:
            # Collector mode — forward spans via OTLP gRPC.
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            exporter = OTLPSpanExporter(endpoint=endpoint)
            provider.add_span_processor(BatchSpanProcessor(exporter))
            mode_log = "OTLP collector at %s"
            mode_arg = endpoint
        else:
            # Console mode — print to stdout, no extra service needed.
            from opentelemetry.sdk.trace.export import (
                ConsoleSpanExporter,
                SimpleSpanProcessor,
            )

            provider.add_span_processor(SimpleSpanProcessor(ConsoleSpanExporter()))
            mode_log = "console/stdout exporter (set OTEL_EXPORTER_OTLP_ENDPOINT to use a collector)"
            mode_arg = None

        trace.set_tracer_provider(provider)
        _tracer = trace.get_tracer(service_name)

        # Auto-instrument libraries (FastAPI instrumented separately via
        # instrument_fastapi_app, called after app creation in app.py).
        try:
            from opentelemetry.instrumentation.celery import CeleryInstrumentor

            CeleryInstrumentor().instrument()
        except ImportError:
            pass
        try:
            from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor

            HTTPXClientInstrumentor().instrument()
        except ImportError:
            pass
        try:
            from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

            SQLAlchemyInstrumentor().instrument()
        except ImportError:
            pass

        if mode_arg:
            logger.info("OTEL tracing initialized for %s (" + mode_log + ")", service_name, mode_arg)
        else:
            logger.info("OTEL tracing initialized for %s (%s)", service_name, mode_log)
    except ImportError:
        logger.warning("opentelemetry SDK not installed, skipping OTEL tracing")
    except Exception as exc:
        logger.warning("Failed to initialize OTEL tracing: %s", exc)


def instrument_fastapi_app(app: Any) -> None:
    """Instrument a FastAPI app instance. Call after app creation."""
    backend = get_settings().OBSERVABILITY_BACKEND
    if backend == "logfire":
        try:
            import logfire

            logfire.instrument_fastapi(app)
            logger.info("Logfire FastAPI instrumentation applied")
        except Exception as exc:
            logger.warning("Failed to instrument FastAPI with Logfire: %s", exc)
    elif backend == "otel":
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app)
            logger.info("OTEL FastAPI instrumentation applied")
        except Exception as exc:
            logger.warning("Failed to instrument FastAPI with OTEL: %s", exc)


def get_tracer() -> Tracer | None:
    """Return the configured tracer, or None if tracing is not set up."""
    return _tracer
