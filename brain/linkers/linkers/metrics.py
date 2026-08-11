"""Linker Prometheus metrics."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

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
READINESS_RECOMPUTES = Counter(
    "brain_readiness_recomputes_total", "Readiness scores recomputed", ["band"]
)
READINESS_LATENCY = Histogram(
    "brain_readiness_seconds",
    "Readiness recompute latency",
    buckets=(0.001, 0.005, 0.01, 0.05, 0.1, 0.25, 0.5, 1.0),
)
