"""Backward-compatible re-export. Prefer ``brain_api.services.ingest_service``."""

from brain_api.services.ingest_service import ingest_envelope

__all__ = ["ingest_envelope"]
