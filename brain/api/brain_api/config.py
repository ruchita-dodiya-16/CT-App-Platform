"""Centralized config via pydantic-settings.

Every var documented in `.env.brain.example`.
Reading config goes through `get_settings()` which is `lru_cache`-d so
test code can override via env without re-reading on every request.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Brain API settings."""

    model_config = SettingsConfigDict(
        env_file=".env.brain", env_file_encoding="utf-8", extra="ignore"
    )

    # Top-level flags
    BRAIN_ENABLED: bool = True

    # API
    BRAIN_API_HOST: str = "0.0.0.0"
    BRAIN_API_PORT: int = 8080
    BRAIN_API_LOG_LEVEL: str = "INFO"
    BRAIN_API_GZIP_MIN_SIZE: int = 1024
    BRAIN_API_REQUEST_ID_HEADER: str = "x-request-id"

    # JWT
    BRAIN_JWT_SECRET: str = Field(default="dev-only-not-for-prod-please-replace-me-32+")
    BRAIN_JWT_ALGORITHM: str = "HS256"
    BRAIN_JWT_AUDIENCE: str = "cognitivtrust-platform"
    BRAIN_JWT_ISSUER: str = "cognitivtrust-platform"

    # Neo4j
    NEO4J_URI: str = "bolt://neo4j-brain:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "brain-neo4j-please-change"
    NEO4J_MAX_CONNECTION_POOL_SIZE: int = 50
    NEO4J_QUERY_TIMEOUT_S: float = 5.0

    # Postgres-brain
    PGB_HOST: str = "postgres-brain"
    PGB_PORT: int = 5432
    PGB_USER: str = "brain"
    PGB_PASSWORD: str = "brain-pg-please-change"
    PGB_DATABASE: str = "brain"
    PGB_MAX_POOL: int = 25

    # Redpanda
    REDPANDA_BOOTSTRAP: str = "redpanda:9092"

    # Redis
    REDIS_URL: str = "redis://redis:6379/3"
    REDIS_NAMESPACE: str = "brain"
    REDIS_CACHE_TTL_S: int = 300

    # Internal hops
    BRAIN_ASSEMBLER_URL: str = "http://brain-assembler:8081"
    BRAIN_EMBEDDER_URL: str = "http://brain-embedder:8082"

    # Audit
    BRAIN_AUDIT_HMAC_KEY: str = "brain-audit-hmac-please-change"
    BRAIN_AUDIT_RETENTION_MONTHS: int = 6
    BRAIN_RBAC_STRICT: bool = True

    # Rate limit
    BRAIN_VERIFY_RATE_PER_MIN: int = 30

    # Optional full DSN override
    BRAIN_DATABASE_URL: str = ""

    # Backend → brain ingest (service auth)
    BRAIN_INGEST_ALLOWED_PRODUCERS: str = "backend"
    BRAIN_INGEST_SHARED_SECRET_CURRENT: str = "dev-shared-secret"
    BRAIN_INGEST_SHARED_SECRET_NEXT: str = ""
    BRAIN_INGEST_MAX_SKEW_SECONDS: int = 300
    BRAIN_INGEST_JWT_ISSUER: str = "backend"
    BRAIN_INGEST_JWT_AUDIENCE: str = "brain-api"
    BRAIN_INGEST_JWT_REQUIRED_ROLE: str = "brain:ingest:write"
    BRAIN_INGEST_JWT_ALLOWED_ALGORITHMS: str = "HS256,RS256,ES256"
    BRAIN_INGEST_JWT_CLOCK_SKEW_SECONDS: int = 60
    BRAIN_INGEST_JWT_JWKS_JSON: str = ""
    BRAIN_INGEST_JWT_JWKS_PATH: str = ""
    BRAIN_INGEST_JWT_HS256_SECRET_CURRENT: str = "dev_brain_ingest_jwt_secret_change_me"
    BRAIN_INGEST_JWT_HS256_SECRET_NEXT: str = ""
    BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD: bool = False

    @property
    def allowed_producers(self) -> set[str]:
        return {p.strip() for p in self.BRAIN_INGEST_ALLOWED_PRODUCERS.split(",") if p.strip()}

    @property
    def jwt_allowed_algorithms(self) -> set[str]:
        return {a.strip().upper() for a in self.BRAIN_INGEST_JWT_ALLOWED_ALGORITHMS.split(",") if a.strip()}

    @property
    def asyncpg_dsn(self) -> str:
        return (
            f"postgresql://{self.PGB_USER}:{self.PGB_PASSWORD}"
            f"@{self.PGB_HOST}:{self.PGB_PORT}/{self.PGB_DATABASE}"
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
