"""Backward-compatible re-export. Prefer ``brain_api.repositories.redis_repository``."""

from brain_api.repositories.redis_repository import RedisClient, redis_client

__all__ = ["RedisClient", "redis_client"]
