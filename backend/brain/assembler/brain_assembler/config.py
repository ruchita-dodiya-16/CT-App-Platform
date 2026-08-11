"""Assembler settings."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.brain", extra="ignore")

    BRAIN_ASSEMBLER_HOST: str = "0.0.0.0"
    BRAIN_ASSEMBLER_PORT: int = 8081
    BRAIN_LOG_LEVEL: str = "INFO"

    NEO4J_URI: str = "bolt://neo4j-brain:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "brain-neo4j-please-change"
    NEO4J_MAX_CONNECTION_POOL_SIZE: int = 50
    NEO4J_QUERY_TIMEOUT_S: float = 5.0

    PGB_HOST: str = "postgres-brain"
    PGB_PORT: int = 5432
    PGB_USER: str = "brain"
    PGB_PASSWORD: str = "brain-pg-please-change"
    PGB_DATABASE: str = "brain"

    REDPANDA_BOOTSTRAP: str = "redpanda:9092"
    REDIS_URL: str = "redis://redis:6379/3"
    REDIS_NAMESPACE: str = "brain"

    LITELLM_BASE_URL: str = "http://litellm-proxy:4000"
    LITELLM_MASTER_KEY: str = "brain-litellm-master-please-change"
    LITELLM_GENERATOR: str = "brain-generator"
    LITELLM_CRITIC: str = "brain-critic"
    LITELLM_REFINER: str = "brain-refiner"

    BRAIN_EMBEDDER_URL: str = "http://brain-embedder:9100"

    BRAIN_ASSEMBLER_PR_TIMEOUT_MS: int = 800
    BRAIN_ASSEMBLER_IDE_TIMEOUT_MS: int = 500
    BRAIN_ASSEMBLER_GOV_TIMEOUT_MS: int = 200
    BRAIN_ASSEMBLER_CHANGE_VIEW_TIMEOUT_MS: int = 2500
    # Two-mode budget: fast path is policy-only (~500ms). When the caller asks
    # for an LLM narrative (?explain=true) the assembler hits litellm, GCR
    # critic, and a refiner loop — collectively much slower. We size the
    # ceiling for the slow path here; brain-api enforces its own 30s wall
    # so this is the inner bound.
    BRAIN_ASSEMBLER_VERIFY_TIMEOUT_MS: int = 25000
    BRAIN_ASSEMBLER_SLACK_QA_TIMEOUT_MS: int = 30000
    BRAIN_ASSEMBLER_COMPLIANCE_TIMEOUT_MS: int = 5000
    BRAIN_ASSEMBLER_NL_QUERY_TIMEOUT_MS: int = 10000

    BRAIN_RERANKER_BATCH: int = 100
    BRAIN_RERANKER_BATCH_WINDOW_MS: int = 50

    BRAIN_TOKEN_BUDGET_DEFAULT: int = 12000

    @property
    def asyncpg_dsn(self) -> str:
        return (
            f"postgresql://{self.PGB_USER}:{self.PGB_PASSWORD}"
            f"@{self.PGB_HOST}:{self.PGB_PORT}/{self.PGB_DATABASE}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
