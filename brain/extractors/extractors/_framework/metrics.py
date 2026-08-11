"""Per-extractor Prometheus metrics."""

from __future__ import annotations

from prometheus_client import Counter, Histogram

EXTRACTOR_LATENCY = Histogram(
    "brain_extractor_seconds",
    "Per-event latency",
    ["extractor", "phase"],
    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)
EXTRACTOR_EVENTS_IN = Counter(
    "brain_extractor_events_in_total", "Inbound events", ["extractor", "topic"]
)
EXTRACTOR_BATCHES = Counter(
    "brain_extractor_batches_total", "Batches written", ["extractor", "atom_type"]
)
EXTRACTOR_DLQ = Counter(
    "brain_extractor_dlq_total", "Events DLQ'd", ["extractor", "reason"]
)
EXTRACTOR_ATOMS_OUT = Counter(
    "brain_extractor_atoms_out_total", "Atoms emitted", ["extractor", "atom_type"]
)
EXTRACTOR_PII_REDACTIONS = Counter(
    "brain_extractor_pii_redactions_total", "PII fields redacted", ["extractor"]
)
