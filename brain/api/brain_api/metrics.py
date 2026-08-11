"""Prometheus metrics. One module so cardinality is centrally managed."""

from __future__ import annotations

from prometheus_client import REGISTRY as DEFAULT_REGISTRY
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

# Lazily attach to the default registry so multiple imports don't redefine
# duplicate collectors.
_REGISTRY: CollectorRegistry = DEFAULT_REGISTRY


def _hist(name: str, doc: str, labels: tuple[str, ...]) -> Histogram:
    try:
        return Histogram(
            name,
            doc,
            labelnames=labels,
            buckets=(0.01, 0.025, 0.05, 0.1, 0.2, 0.5, 1.0, 2.0, 5.0),
            registry=_REGISTRY,
        )
    except ValueError:
        # Already registered (re-import).
        return _REGISTRY._names_to_collectors[name]  # type: ignore[no-any-return,attr-defined]


def _counter(name: str, doc: str, labels: tuple[str, ...]) -> Counter:
    try:
        return Counter(name, doc, labelnames=labels, registry=_REGISTRY)
    except ValueError:
        return _REGISTRY._names_to_collectors[name]  # type: ignore[no-any-return,attr-defined]


def _gauge(name: str, doc: str, labels: tuple[str, ...] = ()) -> Gauge:
    try:
        return Gauge(name, doc, labelnames=labels, registry=_REGISTRY)
    except ValueError:
        return _REGISTRY._names_to_collectors[name]  # type: ignore[no-any-return,attr-defined]


# ---- HTTP layer --------------------------------------------------------
HTTP_REQUEST_LATENCY = _hist(
    "brain_http_request_seconds",
    "HTTP request latency by route + status",
    ("method", "route", "status"),
)
HTTP_REQUESTS_TOTAL = _counter(
    "brain_http_requests_total",
    "HTTP requests total",
    ("method", "route", "status"),
)

# ---- Domain layer ------------------------------------------------------
ATOMS_EMITTED_TOTAL = _counter(
    "brain_atoms_emitted_total",
    "Atoms emitted to bus",
    ("atom_type",),
)
EDGES_WRITTEN_TOTAL = _counter(
    "brain_edges_written_total",
    "Edges written to Neo4j",
    ("edge_type",),
)
NEO4J_QUERY_LATENCY = _hist(
    "brain_neo4j_query_seconds",
    "Neo4j query latency",
    ("kind",),  # read | write
)
LITELLM_LATENCY = _hist(
    "brain_litellm_seconds",
    "LiteLLM latency",
    ("model", "purpose"),  # generator/critic/refiner
)
CACHE_HITS = _counter(
    "brain_cache_hits_total",
    "Cache hits",
    ("strategy",),
)
CACHE_MISSES = _counter(
    "brain_cache_misses_total",
    "Cache misses",
    ("strategy",),
)

# ---- Verify ------------------------------------------------------------
VERIFY_LATENCY = _hist(
    "brain_verify_seconds",
    "Verify latency",
    ("explain",),
)
VERIFY_VERDICT = _counter(
    "brain_verify_verdict_total",
    "Verify verdicts",
    ("verdict",),
)

# ---- Audit + Tenancy ---------------------------------------------------
AUDIT_APPENDED = _counter(
    "brain_audit_appended_total", "Audit log rows appended", ("surface",)
)
RBAC_DENIED = _counter("brain_rbac_denied_total", "Cross-tenant denials", ("route",))


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(_REGISTRY), "text/plain; version=0.0.4; charset=utf-8"
