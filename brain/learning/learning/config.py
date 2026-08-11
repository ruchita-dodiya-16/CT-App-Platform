"""Learning subsystem settings."""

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
    POSTGRES_BRAIN_DSN: str = "postgresql://brain:brain-pg-please-change@postgres-brain:5432/brain"

    BROKER_URL: str = "redis://redis:6379/4"
    RESULT_BACKEND: str = "redis://redis:6379/5"

    SLACK_BOT_TOKEN: str = ""
    SLACK_SIGNING_SECRET: str = ""

    DECAY_HALF_LIFE_DAYS: float = 14.0
    UNCERTAINTY_LOW: float = 0.4
    UNCERTAINTY_HIGH: float = 0.7

    RERANKER_EVAL_DELTA: float = 0.02

    BRAIN_LOG_LEVEL: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
