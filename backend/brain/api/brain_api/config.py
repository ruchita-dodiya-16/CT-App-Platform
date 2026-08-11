"""Centralized config via pydantic-settings.

Every var documented in `.env.brain.example`.
Reading config goes through `get_settings()` which is `lru_cache`-d so
test code can override via env without re-reading on every request.
"""

from __future__ import annotations

import os
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from brain_api.logging_config import get_logger

_log = get_logger(__name__)
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env.brain"
_PRS_DEFAULT_ON_FIELDS = (
    "BRAIN_READINESS_V2_ENABLED",
    "PRS_V2_ENABLED",
    "PRS_PROJECT_ROLLUP_ENABLED",
    "PRS_PROJECTION_ENABLED",
    "PRS_GATE_RECOMMENDATION_ENABLED",
    "PRS_BROKER_ENABLED",
    "PRS_SURFACE_UI_ENABLED",
    "PRS_SURFACE_PR_COMMENT_ENABLED",
    "PRS_SURFACE_SLACK_ENABLED",
    "PRS_SURFACE_CI_ENABLED",
    "PRS_SURFACE_MCP_ENABLED",
    "PRS_SIGNAL_SINK_ENABLED",
    "PRS_SIGNAL_PROJECTOR_ENABLED",
    "PRS_OUTCOME_JOINER_ENABLED",
    "PRS_ACTIVE_LEARNING_ENABLED",
    "PRS_WEIGHTS_CALIBRATION_ENABLED",
    "PRS_WEIGHTS_PROMOTION_ENABLED",
)


def _enabled_unless_explicitly_false(value: object, *, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    normalized = str(value).strip().lower()
    if not normalized:
        return default
    return normalized != "false"


class Settings(BaseSettings):
    """Brain API settings."""

    model_config = SettingsConfigDict(env_file=".env.brain", env_file_encoding="utf-8", extra="ignore")

    # Top-level flags
    BRAIN_ENABLED: bool = True

    # API
    BRAIN_API_HOST: str = "0.0.0.0"  # nosec B104 — container service, bind-all is correct
    BRAIN_API_PORT: int = 8080
    BRAIN_API_LOG_LEVEL: str = "INFO"
    BRAIN_API_GZIP_MIN_SIZE: int = 1024
    BRAIN_API_REQUEST_ID_HEADER: str = "x-request-id"

    # JWT — shared with platform backend.
    # When left empty, falls back to JWT_SECRET env var so both services can
    # reuse one secret in the default single-machine deployment.
    BRAIN_JWT_SECRET: str = ""
    BRAIN_JWT_ALGORITHM: str = "HS256"
    # Leave empty to skip audience / issuer verification (required when reusing
    # the platform token which omits those claims).
    BRAIN_JWT_AUDIENCE: str = ""
    BRAIN_JWT_ISSUER: str = ""

    @field_validator("BRAIN_JWT_SECRET", mode="before")
    @classmethod
    def _resolve_jwt_secret(cls, v: str) -> str:
        """Fall back to JWT_SECRET when BRAIN_JWT_SECRET is empty or unset."""
        if not v or not str(v).strip():
            return os.environ.get("JWT_SECRET", "dev-only-not-for-prod-please-replace-me-32+")
        return v

    # Neo4j
    NEO4J_URI: str = "bolt://neo4j-brain:7687"
    NEO4J_USER: str = "neo4j"
    NEO4J_PASSWORD: str = "brain-neo4j-please-change"  # noqa: S105 — dev default; set via env in prod
    NEO4J_MAX_CONNECTION_POOL_SIZE: int = 50
    NEO4J_QUERY_TIMEOUT_S: float = 5.0

    # Postgres-brain (accept BRAIN_DB_* from platform compose / .env)
    PGB_HOST: str = Field(
        default="postgres-brain",
        validation_alias=AliasChoices("PGB_HOST", "BRAIN_DB_HOST"),
    )
    PGB_PORT: int = Field(
        default=5432,
        validation_alias=AliasChoices("PGB_PORT", "BRAIN_DB_PORT"),
    )
    PGB_USER: str = Field(
        default="brain_user",
        validation_alias=AliasChoices("PGB_USER", "BRAIN_DB_USER"),
    )
    PGB_PASSWORD: str = Field(  # noqa: S105 — dev default; set via env in prod
        default="brain_pass",
        validation_alias=AliasChoices("PGB_PASSWORD", "BRAIN_DB_PASSWORD"),
    )
    PGB_DATABASE: str = Field(
        default="brain",
        validation_alias=AliasChoices("PGB_DATABASE", "BRAIN_DB_NAME"),
    )
    PGB_MAX_POOL: int = 25

    # Redpanda
    REDPANDA_BOOTSTRAP: str = "redpanda:9092"

    # Redis
    REDIS_URL: str = "redis://redis:6379/3"
    REDIS_NAMESPACE: str = "brain"
    REDIS_CACHE_TTL_S: int = 300

    # Internal hops
    BRAIN_ASSEMBLER_URL: str = "http://brain-assembler:8081"
    # The embedder serves on 9100 (see embedder/Dockerfile). The previous
    # 8082 default pointed at nothing (and collides with redpanda), which made
    # /v1/search return 503. Keep this aligned with the container's listen port.
    BRAIN_EMBEDDER_URL: str = "http://brain-embedder:9100"

    # Audit
    BRAIN_AUDIT_HMAC_KEY: str = "brain-audit-hmac-please-change"
    BRAIN_AUDIT_RETENTION_MONTHS: int = 6
    BRAIN_RBAC_STRICT: bool = True
    # Production default: user-facing Brain routes authorize from the signed
    # Platform AccessContext only. Set true temporarily for legacy rollout.
    BRAIN_ACCEPT_USER_JWT: bool = False

    # X-Brain-Access-Context integrity. The platform backend stamps the user's
    # authorization context (org_id, role, repo scopes…) and the Brain read
    # routes trust it. Without a signature a caller who can reach brain-api on
    # the network could forge an admin / cross-org context. We HMAC-sign the
    # header value (sent in X-Brain-Access-Context-Sig) and verify it here.
    # The signing secret defaults to BRAIN_JWT_SECRET, which the platform
    # already shares with brain-api (it mints user JWTs with the same key), so
    # no extra config is required in the default deployment. Set REQUIRE to
    # false only for a controlled legacy rollout.
    BRAIN_ACCESS_CONTEXT_REQUIRE_SIGNATURE: bool = True
    BRAIN_ACCESS_CONTEXT_HMAC_SECRET: str = ""
    BRAIN_ACCESS_CONTEXT_HMAC_SECRET_NEXT: str = ""
    BRAIN_ACCESS_CONTEXT_MAX_SKEW_SECONDS: int = 300

    @property
    def access_context_hmac_secrets(self) -> list[str]:
        """Ordered HMAC secrets accepted for the access-context signature.

        Falls back to BRAIN_JWT_SECRET so the default single-secret deployment
        works without extra env. The NEXT slot enables zero-downtime rotation.
        """
        secrets = [
            self.BRAIN_ACCESS_CONTEXT_HMAC_SECRET or self.BRAIN_JWT_SECRET,
            self.BRAIN_ACCESS_CONTEXT_HMAC_SECRET_NEXT,
        ]
        return [s for s in secrets if s]

    # Rate limit
    BRAIN_VERIFY_RATE_PER_MIN: int = 30
    BRAIN_READINESS_CACHE_TTL_S: int = 600
    BRAIN_READINESS_WEIGHTS_CACHE_TTL_S: int = 3600
    BRAIN_READINESS_RECOMPUTE_DEBOUNCE_S: int = 30
    BRAIN_READINESS_MV_REFRESH_INTERVAL_S: int = 300
    BRAIN_READINESS_RECOMPUTE_BUDGET_MS: int = 1500
    BRAIN_READINESS_PREVIEW_BUDGET_MS: int = 800
    BRAIN_READINESS_EXPLAIN_BUDGET_MS: int = 2000
    BRAIN_READINESS_EXPLAINER_VERSION: str = "prs_explainer_v1"
    BRAIN_READINESS_V2_ENABLED: bool = True

    PRS_V2_ENABLED: bool = True
    PRS_V1_SUNSET_AT: datetime | None = None
    PRS_PROJECT_ROLLUP_ENABLED: bool = True
    PRS_PROJECTION_ENABLED: bool = True
    PRS_GATE_RECOMMENDATION_ENABLED: bool = True
    # PRS_LLM_EXPLAIN_ENABLED stays False: enabling without a configured
    # PRS_LLM_PROVIDER + PRS_LLM_MODEL crashes startup via prs_flags() validation.
    # The deterministic fallback path renders explanations without an LLM.
    PRS_LLM_EXPLAIN_ENABLED: bool = False
    PRS_LLM_PROVIDER: str | None = None
    PRS_LLM_MODEL: str | None = None
    PRS_LLM_MAX_TOKENS: int = 800
    PRS_LLM_TIMEOUT_MS: int = 15000
    PRS_LLM_RETRY_BUDGET: int = 1
    PRS_BROKER_ENABLED: bool = True
    PRS_SURFACE_UI_ENABLED: bool = True
    PRS_SURFACE_PR_COMMENT_ENABLED: bool = True
    PRS_SURFACE_SLACK_ENABLED: bool = True
    PRS_SURFACE_CI_ENABLED: bool = True
    PRS_SURFACE_MCP_ENABLED: bool = True
    PRS_SIGNAL_SINK_ENABLED: bool = True
    PRS_SIGNAL_PROJECTOR_ENABLED: bool = True
    PRS_OUTCOME_JOINER_ENABLED: bool = True
    PRS_OUTCOME_JOIN_INTERVAL_S: int = 300
    PRS_ACTIVE_LEARNING_ENABLED: bool = True
    PRS_WEIGHTS_CALIBRATION_ENABLED: bool = True
    PRS_WEIGHTS_PROMOTION_ENABLED: bool = True
    BRAIN_INTERNAL_DB_DSN: str | None = None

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
    # The platform backend signs the service JWT with the env var
    # ``BRAIN_INGEST_JWT_HS256_SECRET`` (no suffix); brain-api historically
    # only read the rotation-aware ``..._CURRENT`` / ``..._NEXT`` pair.
    # Accept both names so a single value in either env file works on both
    # sides — silently defaulting brain-api to the dev secret while backend
    # signs with a real one is what caused every ingest to 401.
    BRAIN_INGEST_JWT_HS256_SECRET_CURRENT: str = Field(
        default="dev_brain_ingest_jwt_secret_change_me",
        validation_alias=AliasChoices(
            "BRAIN_INGEST_JWT_HS256_SECRET_CURRENT",
            "BRAIN_INGEST_JWT_HS256_SECRET",
        ),
    )
    BRAIN_INGEST_JWT_HS256_SECRET_NEXT: str = Field(
        default="",
        validation_alias=AliasChoices(
            "BRAIN_INGEST_JWT_HS256_SECRET_NEXT",
            "BRAIN_INGEST_JWT_HS256_SECRET_ROTATING",
        ),
    )
    BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD: bool = False
    BRAIN_INGEST_TOPIC_RELAY_ENABLED: bool = True

    @field_validator("PRS_V1_SUNSET_AT", mode="before")
    @classmethod
    def _prs_v1_sunset_empty_is_none(cls, value: object) -> object:
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator(*_PRS_DEFAULT_ON_FIELDS, mode="before")
    @classmethod
    def _prs_flags_default_on(cls, value: object) -> bool:
        return _enabled_unless_explicitly_false(value, default=True)

    @property
    def allowed_producers(self) -> set[str]:
        return {p.strip() for p in self.BRAIN_INGEST_ALLOWED_PRODUCERS.split(",") if p.strip()}

    @property
    def jwt_allowed_algorithms(self) -> set[str]:
        return {a.strip().upper() for a in self.BRAIN_INGEST_JWT_ALLOWED_ALGORITHMS.split(",") if a.strip()}

    @property
    def asyncpg_dsn(self) -> str:
        return f"postgresql://{self.PGB_USER}:{self.PGB_PASSWORD}@{self.PGB_HOST}:{self.PGB_PORT}/{self.PGB_DATABASE}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


class PRSFlags(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    PRS_V2_ENABLED: bool
    PRS_V1_SUNSET_AT: datetime | None
    PRS_PROJECT_ROLLUP_ENABLED: bool
    PRS_PROJECTION_ENABLED: bool
    PRS_GATE_RECOMMENDATION_ENABLED: bool
    PRS_LLM_EXPLAIN_ENABLED: bool
    PRS_LLM_PROVIDER: str | None
    PRS_LLM_MODEL: str | None
    PRS_LLM_MAX_TOKENS: int
    PRS_LLM_TIMEOUT_MS: int
    PRS_LLM_RETRY_BUDGET: int
    PRS_BROKER_ENABLED: bool
    PRS_SURFACE_UI_ENABLED: bool
    PRS_SURFACE_PR_COMMENT_ENABLED: bool
    PRS_SURFACE_SLACK_ENABLED: bool
    PRS_SURFACE_CI_ENABLED: bool
    PRS_SURFACE_MCP_ENABLED: bool
    PRS_SIGNAL_SINK_ENABLED: bool
    PRS_SIGNAL_PROJECTOR_ENABLED: bool
    PRS_OUTCOME_JOINER_ENABLED: bool
    PRS_OUTCOME_JOIN_INTERVAL_S: int
    PRS_ACTIVE_LEARNING_ENABLED: bool
    PRS_WEIGHTS_CALIBRATION_ENABLED: bool
    PRS_WEIGHTS_PROMOTION_ENABLED: bool
    BRAIN_INTERNAL_DB_DSN: str | None

    def is_enabled_for(self, org_id: int, key: str) -> bool:
        _ = org_id
        return bool(getattr(self, key))


def _load_raw_env() -> dict[str, str]:
    raw = dict(os.environ)
    if not _ENV_FILE.exists():
        return raw
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        raw.setdefault(key.strip(), value.strip().strip('"').strip("'"))
    return raw


def _require_env(raw_env: dict[str, str], name: str) -> None:
    if name in raw_env:
        return
    _log.error("brain_api.prs.missing_env", env_var=name)
    raise RuntimeError(f"missing required PRS env var: {name}")


def prs_flags(settings: Settings | None = None) -> PRSFlags:
    settings = settings or get_settings()
    raw_env = _load_raw_env()
    if settings.PRS_LLM_EXPLAIN_ENABLED:
        _require_env(raw_env, "PRS_LLM_PROVIDER")
        _require_env(raw_env, "PRS_LLM_MODEL")
        if not settings.PRS_LLM_PROVIDER:
            raise RuntimeError("missing required PRS env var: PRS_LLM_PROVIDER")
        if not settings.PRS_LLM_MODEL:
            raise RuntimeError("missing required PRS env var: PRS_LLM_MODEL")
    return PRSFlags(
        PRS_V2_ENABLED=settings.PRS_V2_ENABLED,
        PRS_V1_SUNSET_AT=settings.PRS_V1_SUNSET_AT,
        PRS_PROJECT_ROLLUP_ENABLED=settings.PRS_PROJECT_ROLLUP_ENABLED,
        PRS_PROJECTION_ENABLED=settings.PRS_PROJECTION_ENABLED,
        PRS_GATE_RECOMMENDATION_ENABLED=settings.PRS_GATE_RECOMMENDATION_ENABLED,
        PRS_LLM_EXPLAIN_ENABLED=settings.PRS_LLM_EXPLAIN_ENABLED,
        PRS_LLM_PROVIDER=settings.PRS_LLM_PROVIDER,
        PRS_LLM_MODEL=settings.PRS_LLM_MODEL,
        PRS_LLM_MAX_TOKENS=settings.PRS_LLM_MAX_TOKENS,
        PRS_LLM_TIMEOUT_MS=settings.PRS_LLM_TIMEOUT_MS,
        PRS_LLM_RETRY_BUDGET=settings.PRS_LLM_RETRY_BUDGET,
        PRS_BROKER_ENABLED=settings.PRS_BROKER_ENABLED,
        PRS_SURFACE_UI_ENABLED=settings.PRS_SURFACE_UI_ENABLED,
        PRS_SURFACE_PR_COMMENT_ENABLED=settings.PRS_SURFACE_PR_COMMENT_ENABLED,
        PRS_SURFACE_SLACK_ENABLED=settings.PRS_SURFACE_SLACK_ENABLED,
        PRS_SURFACE_CI_ENABLED=settings.PRS_SURFACE_CI_ENABLED,
        PRS_SURFACE_MCP_ENABLED=settings.PRS_SURFACE_MCP_ENABLED,
        PRS_SIGNAL_SINK_ENABLED=settings.PRS_SIGNAL_SINK_ENABLED,
        PRS_SIGNAL_PROJECTOR_ENABLED=settings.PRS_SIGNAL_PROJECTOR_ENABLED,
        PRS_OUTCOME_JOINER_ENABLED=settings.PRS_OUTCOME_JOINER_ENABLED,
        PRS_OUTCOME_JOIN_INTERVAL_S=settings.PRS_OUTCOME_JOIN_INTERVAL_S,
        PRS_ACTIVE_LEARNING_ENABLED=settings.PRS_ACTIVE_LEARNING_ENABLED,
        PRS_WEIGHTS_CALIBRATION_ENABLED=settings.PRS_WEIGHTS_CALIBRATION_ENABLED,
        PRS_WEIGHTS_PROMOTION_ENABLED=settings.PRS_WEIGHTS_PROMOTION_ENABLED,
        BRAIN_INTERNAL_DB_DSN=settings.BRAIN_INTERNAL_DB_DSN,
    )
