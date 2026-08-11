"""Business logic layer — orchestrates repositories and governance."""

from brain_api.services.ingest_service import ingest_envelope

__all__ = ["ingest_envelope"]
