"""Linker Prometheus metrics."""

from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

LINKER_LATENCY = Histogram(
    "brain_linker_seconds",
    "Per-event linker latency",
    ["linker"],
    buckets=(0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
LINKER_EDGES = Counter(
    "brain_linker_edges_total", "Edges written", ["linker", "edge_type"]
)
LINKER_ERRORS = Counter(
    "brain_linker_errors_total", "Linker errors", ["linker", "reason"]
)
READINESS_COMPUTE_SECONDS = Histogram(
    "brain_readiness_compute_seconds",
    "Readiness compute latency",
    ["org_id", "degraded"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0),
)
READINESS_BAND_TOTAL = Counter(
    "brain_readiness_band_total",
    "Readiness band totals",
    ["band", "org_id"],
)
READINESS_DEGRADED_TOTAL = Counter(
    "brain_readiness_degraded_total",
    "Readiness degraded totals",
    ["reason"],
)
READINESS_RECOMPUTES_TOTAL = Counter(
    "brain_readiness_recomputes_total",
    "Readiness recomputes",
    ["trigger", "org_id"],
)
READINESS_EMIT_FAILED_TOTAL = Counter(
    "brain_readiness_emit_failed_total",
    "Readiness emit failures",
    ["topic"],
)
READINESS_WEIGHTS_VERSION_INFO = Gauge(
    "brain_readiness_weights_version_info",
    "Readiness weights version info",
    ["org_id", "version"],
)
READINESS_CACHE_HIT_RATIO = Gauge(
    "brain_readiness_cache_hit_ratio",
    "Readiness cache hit ratio",
    ["org_id"],
)
