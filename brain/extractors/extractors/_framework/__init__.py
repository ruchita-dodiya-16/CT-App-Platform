"""BaseExtractor framework — ADR-009.

The ONLY sanctioned way to write an extractor. Lifecycle is fixed and the PII
gate is mandatory pre-emit. New extractors require schema review.
"""

from extractors._framework.base import (
    BaseExtractor,
    ExtractorContext,
    ExtractorResult,
    PollingExtractor,
    WebhookExtractor,
)
from extractors._framework.batch_writer import BatchWriter
from extractors._framework.dlq import dlq_emit
from extractors._framework.metrics import (
    EXTRACTOR_BATCHES,
    EXTRACTOR_DLQ,
    EXTRACTOR_EVENTS_IN,
    EXTRACTOR_LATENCY,
)
from extractors._framework.neo4j_writer import Neo4jWriter
from extractors._framework.pii_gate import PIIGate, default_gate
from extractors._framework.producer import producer

__all__ = [
    "BaseExtractor",
    "BatchWriter",
    "EXTRACTOR_BATCHES",
    "EXTRACTOR_DLQ",
    "EXTRACTOR_EVENTS_IN",
    "EXTRACTOR_LATENCY",
    "ExtractorContext",
    "ExtractorResult",
    "Neo4jWriter",
    "PIIGate",
    "PollingExtractor",
    "WebhookExtractor",
    "default_gate",
    "dlq_emit",
    "producer",
]
