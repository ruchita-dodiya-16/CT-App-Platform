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
    REDIS_NAMESPACE: str = "brain"
    REDIS_CACHE_TTL_S: int = 300
    PGB_HOST: str = "postgres-brain"
    PGB_PORT: int = 5432
    PGB_USER: str = "brain"
    PGB_PASSWORD: str = "brain-pg-please-change"
    PGB_DATABASE: str = "brain"
    POSTGRES_BRAIN_DSN: str | None = None

    BROKER_URL: str = "redis://redis:6379/4"
    RESULT_BACKEND: str = "redis://redis:6379/5"

    EMBEDDER_URL: str = "http://brain-embedder:9100"
    OWNERSHIP_LOOKBACK_DAYS: int = 90

    READINESS_KNN_K: int = 10
    READINESS_KNN_MIN_SIM: float = 0.7

    BRAIN_LOG_LEVEL: str = "INFO"

    @property
    def postgres_brain_dsn(self) -> str:
        if self.POSTGRES_BRAIN_DSN:
            return self.POSTGRES_BRAIN_DSN
        return (
            f"postgresql://{self.PGB_USER}:{self.PGB_PASSWORD}"
            f"@{self.PGB_HOST}:{self.PGB_PORT}/{self.PGB_DATABASE}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
