"""Linker subsystem settings."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.brain", extra="ignore")

    REDPANDA_BOOTSTRAP: str = "redpanda:9092"
    NEO4J_URI: str = "bolt://neo4j-brain:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "brain-neo4j-please-change"
    REDIS_URL: str = "redis://redis:6379/3"
    POSTGRES_BRAIN_DSN: str = "postgresql://brain:brain@postgres-brain:5432/brain"

    BROKER_URL: str = "redis://redis:6379/4"
    RESULT_BACKEND: str = "redis://redis:6379/5"

    EMBEDDER_URL: str = "http://brain-embedder:9100"
    OWNERSHIP_LOOKBACK_DAYS: int = 90

    READINESS_KNN_K: int = 10
    READINESS_KNN_MIN_SIM: float = 0.7

    BRAIN_LOG_LEVEL: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
