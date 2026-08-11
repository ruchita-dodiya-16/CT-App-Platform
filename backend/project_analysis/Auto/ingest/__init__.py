"""Unified finding ingest — normalizes scanner outputs into a canonical model."""

from project_analysis.Auto.ingest.errors import IngestError, ParseError
from project_analysis.Auto.ingest.models import UnifiedFinding
from project_analysis.Auto.ingest.normalizer import (
    parse_findings,
    parse_findings_from_dict,
    to_engine_finding,
)

__all__ = [
    "IngestError",
    "ParseError",
    "UnifiedFinding",
    "parse_findings",
    "parse_findings_from_dict",
    "to_engine_finding",
]
