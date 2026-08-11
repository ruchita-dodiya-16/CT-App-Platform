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


def _hist_ms(name: str, doc: str, labels: tuple[str, ...]) -> Histogram:
    try:
        return Histogram(
            name,
            doc,
            labelnames=labels,
            buckets=(10, 25, 50, 100, 200, 500, 1000, 2000, 5000),
            registry=_REGISTRY,
        )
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

READINESS_API_LATENCY = _hist(
    "brain_readiness_api_latency_seconds",
    "Readiness API latency",
    ("route", "status"),
)
READINESS_PREVIEW_IDEMPOTENT_HITS_TOTAL = _counter(
    "brain_readiness_preview_idempotent_hits_total",
    "Readiness preview idempotent cache hits",
    ("org_id",),
)
API_PRS_READ_CHANGE_TOTAL = _counter(
    "api_prs_read_change_total",
    "PRS change reads",
    ("org_id", "status"),
)
API_PRS_READ_CHANGE_LATENCY_MS = _hist_ms(
    "api_prs_read_change_latency_ms",
    "PRS change read latency in ms",
    ("org_id", "status"),
)
API_PRS_READ_PROJECT_TOTAL = _counter(
    "api_prs_read_project_total",
    "PRS project reads",
    ("org_id", "status"),
)
API_PRS_READ_PROJECT_LATENCY_MS = _hist_ms(
    "api_prs_read_project_latency_ms",
    "PRS project read latency in ms",
    ("org_id", "status"),
)
API_PRS_READ_PROJECTION_TOTAL = _counter(
    "api_prs_read_projection_total",
    "PRS projection reads",
    ("org_id", "status"),
)
API_PRS_READ_PROJECTION_LATENCY_MS = _hist_ms(
    "api_prs_read_projection_latency_ms",
    "PRS projection latency in ms",
    ("org_id", "status"),
)
API_PRS_READ_TIMESERIES_TOTAL = _counter(
    "api_prs_read_timeseries_total",
    "PRS timeseries reads",
    ("org_id", "status"),
)
API_PRS_READ_TIMESERIES_LATENCY_MS = _hist_ms(
    "api_prs_read_timeseries_latency_ms",
    "PRS timeseries latency in ms",
    ("org_id", "status"),
)
API_PRS_READ_WEIGHTS_TOTAL = _counter(
    "api_prs_read_weights_total",
    "PRS weights reads",
    ("org_id", "status"),
)
API_PRS_READ_WEIGHTS_LATENCY_MS = _hist_ms(
    "api_prs_read_weights_latency_ms",
    "PRS weights latency in ms",
    ("org_id", "status"),
)
API_PRS_PRESENTATION_RENDER_TOTAL = _counter(
    "api_prs_presentation_render_total",
    "PRS presentation renders",
    ("org_id", "surface", "status"),
)
API_PRS_PRESENTATION_RENDER_LATENCY_MS = _hist_ms(
    "api_prs_presentation_render_latency_ms",
    "PRS presentation render latency in ms",
    ("org_id", "surface", "status"),
)
BRAIN_PRS_EXPLAINER_RUN_TOTAL = _counter(
    "brain_prs_explainer_run_total",
    "PRS explainer runs",
    ("org_id", "status"),
)
BRAIN_PRS_EXPLAINER_RUN_LATENCY_MS = _hist_ms(
    "brain_prs_explainer_run_latency_ms",
    "PRS explainer latency in ms",
    ("org_id", "status"),
)
BRAIN_PRS_AGGREGATION_COMPUTE_TOTAL = _counter(
    "brain_prs_aggregation_compute_total",
    "PRS aggregation runs",
    ("org_id", "status"),
)
BRAIN_PRS_AGGREGATION_COMPUTE_LATENCY_MS = _hist_ms(
    "brain_prs_aggregation_compute_latency_ms",
    "PRS aggregation latency in ms",
    ("org_id", "status"),
)
BRAIN_PRS_PROJECTION_COMPUTE_TOTAL = _counter(
    "brain_prs_projection_compute_total",
    "PRS projection runs",
    ("org_id", "status"),
)
BRAIN_PRS_PROJECTION_COMPUTE_LATENCY_MS = _hist_ms(
    "brain_prs_projection_compute_latency_ms",
    "PRS projection latency in ms",
    ("org_id", "status"),
)
BRAIN_PRS_USAGE_OBSERVE_TOTAL = _counter(
    "brain_prs_usage_observe_total",
    "PRS usage observe runs",
    ("org_id", "surface", "status"),
)
BRAIN_PRS_USAGE_OBSERVE_LATENCY_MS = _hist_ms(
    "brain_prs_usage_observe_latency_ms",
    "PRS usage observe latency in ms",
    ("org_id", "surface", "status"),
)
BRAIN_PRS_USAGE_EVENTS_TOTAL = _counter(
    "brain_prs_usage_events_total",
    "PRS usage events",
    ("surface", "action_taken", "accepted"),
)
BRAIN_PRS_USAGE_EVENTS_FAILED_TOTAL = _counter(
    "brain_prs_usage_events_failed_total",
    "PRS usage event failures",
    ("reason",),
)
PRS_V1_DEPRECATED_CALLS_TOTAL = _counter(
    "prs_v1_deprecated_calls_total",
    "Deprecated PRS v1 calls",
    ("route",),
)
BRAIN_PRS_EXPLAINER_FALLBACK_TOTAL = _counter(
    "brain_prs_explainer_fallback_total",
    "PRS explainer fallback count",
    ("reason",),
)
BRAIN_PRS_EXPLAINER_REDACTOR_ERROR_TOTAL = _counter(
    "brain_prs_explainer_redactor_error_total",
    "PRS explainer redactor failures",
    (),
)

# ---- Audit + Tenancy ---------------------------------------------------
AUDIT_APPENDED = _counter(
    "brain_audit_appended_total", "Audit log rows appended", ("surface",)
)
RBAC_DENIED = _counter("brain_rbac_denied_total", "Cross-tenant denials", ("route",))


def render_metrics() -> tuple[bytes, str]:
    return generate_latest(_REGISTRY), "text/plain; version=0.0.4; charset=utf-8"
