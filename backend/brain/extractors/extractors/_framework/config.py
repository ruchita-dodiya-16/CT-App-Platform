"""Extractor settings."""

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
    POSTGRES_BRAIN_DSN: str = "postgresql://brain_user:brain_pass@postgres-brain:5432/brain"
    MINIO_ENDPOINT: str = "minio:9000"
    MINIO_ACCESS_KEY: str = "brainminio"
    MINIO_SECRET_KEY: str = "brainminio-please-change"

    BRAIN_BATCH_SIZE: int = 100
    BRAIN_BATCH_TIMEOUT_MS: int = 500
    BRAIN_DLQ_TOPIC: str = "raw.dlq"
    BRAIN_PII_GATE_STRICT: bool = True
    BRAIN_LOG_LEVEL: str = "INFO"
    # WebhookExtractor.consume_loop: earliest replays on fresh group (local dev);
    # set to `latest` in prod if you want only new bus traffic after deploy.
    BRAIN_STREAM_KAFKA_AUTO_OFFSET_RESET: str = "earliest"

    NVD_API_KEY: str = ""
    GITHUB_API_TOKEN: str = ""
    GHSA_TOKEN: str = ""
    OSV_API_BASE: str = "https://api.osv.dev"
    EPSS_BASE: str = "https://api.first.org/data/v1/epss"
    CISA_KEV_URL: str = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"

    BRAIN_EMBEDDER_URL: str = "http://brain-embedder:9100"

    LITELLM_BASE_URL: str = "http://litellm-proxy:4000"
    LITELLM_MASTER_KEY: str = "brain-litellm-master-please-change"
    LITELLM_EXTRACTOR_MODEL: str = "brain-critic"

    BRAIN_SLACK_LLM_ENABLED: bool = False

    BROKER_URL: str = "redis://redis:6379/4"
    RESULT_BACKEND: str = "redis://redis:6379/5"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
