"""Backward-compatible re-export. Prefer ``brain_api.repositories.redpanda_repository``."""

from brain_api.repositories.redpanda_repository import RedpandaProducer, redpanda_producer

__all__ = ["RedpandaProducer", "redpanda_producer"]
