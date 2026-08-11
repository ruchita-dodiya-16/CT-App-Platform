"""
Application configuration — single source of truth for environment-driven settings.

Usage::

    from core.config import get_settings
    settings = get_settings()
"""

from __future__ import annotations

import logging as _logging
import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Optional

from core.env_flags import env_flag_enabled

_cfg_logger = _logging.getLogger(__name__)


def _default_slack_bot_scopes() -> str:
    """Bot scopes for full workspace monitoring + communication + future extensibility.

    Covers:
    - Message history (public/private/DM/group DM)
    - Mentions and commands
    - Channel management and joining
    - Messaging and notifications
    - Files and reactions
    - User, team, and metadata access
    - Advanced features (links, lists, user groups)

    Note:
    - This is a SUPERSET of scopes (over-permissioned intentionally for future use)
    - Some scopes may require Slack approval or admin privileges
    """

    return (
        "app_mentions:read,"
        "bookmarks:read,"
        "bookmarks:write,"
        "channels:history,"
        "channels:join,"
        "channels:read,"
        "chat:write,"
        "chat:write.public,"
        "commands,"
        "dnd:read,"
        "emoji:read,"
        "files:read,"
        "files:write,"
        "groups:history,"
        "groups:read,"
        "groups:write,"
        "im:history,"
        "im:read,"
        "im:write,"
        "incoming-webhook,"
        "links:read,"
        "links:write,"
        "lists:read,"
        "metadata.message:read,"
        "mpim:history,"
        "mpim:read,"
        "mpim:write,"
        "pins:read,"
        "reactions:read,"
        "reactions:write,"
        "search:read.users,"
        "team:read,"
        "usergroups:read,"
        "usergroups:write,"
        "users:read,"
        "users.profile:read,"
        "users:read.email,"
        "users:write"
    )


@dataclass
class Settings:
    # --- JWT / Auth ---
    JWT_SECRET: str = field(default_factory=lambda: os.getenv("JWT_SECRET", "dev_secret_change_me"))
    JWT_ALGORITHM: str = field(default_factory=lambda: os.getenv("JWT_ALGORITHM", "HS256"))
    JWT_EXPIRY_HOURS: float = field(default_factory=lambda: float(os.getenv("JWT_EXPIRY_HOURS", "24")))
    JWT_EXPIRES_MIN: int = field(default_factory=lambda: int(os.getenv("JWT_EXPIRES_MIN", "43200")))
    ENCRYPTION_KEY: str = field(default_factory=lambda: os.getenv("ENCRYPTION_KEY", ""))

    # --- Deployment mode ---
    # "cloud"   — platform-managed OAuth/App-install for all integrations.
    # "on_prem" — manual credential entry only (PAT, API key, manifest wizard).
    DEPLOYMENT_MODE: str = field(default_factory=lambda: os.getenv("DEPLOYMENT_MODE", "cloud"))

    # --- URLs ---
    FRONTEND_URL: str = field(
        default_factory=lambda: (os.getenv("FRONTEND_URL") or "http://localhost:8080").rstrip("/")
    )
    BACKEND_URL: str = field(
        default_factory=lambda: (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip(
            "/"
        )
    )
    SSO_CALLBACK_BASE: str = field(
        default_factory=lambda: (
            os.getenv("SSO_CALLBACK_BASE")
            or os.getenv("API_BASE_URL")
            or os.getenv("API_BASE")
            or "http://localhost/api"
        )
    )

    # --- Database ---
    DATABASE_URL: Optional[str] = field(default_factory=lambda: os.getenv("DATABASE_URL"))
    DB_HOST: str = field(default_factory=lambda: os.getenv("DB_HOST", "localhost"))
    DB_PORT: int = field(default_factory=lambda: int(os.getenv("DB_PORT", "5432")))
    DB_USER: str = field(default_factory=lambda: os.getenv("DB_USER", "ct_user"))
    DB_PASSWORD: str = field(default_factory=lambda: os.getenv("DB_PASSWORD", "ct_pass"))
    DB_NAME: str = field(default_factory=lambda: os.getenv("DB_NAME", "ct_platform"))

    REDIS_URL: str = field(default_factory=lambda: os.getenv("REDIS_URL", "redis://localhost:6379/0"))
    RATE_LIMIT_ENABLED: bool = field(default_factory=lambda: os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true")

    # --- Backend -> Brain ingest bridge ---
    BRAIN_INGEST_ENABLED: bool = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_ENABLED", "false").lower() == "true"
    )
    # Default to HTTPS for inter-service communication.
    # Plain HTTP should only be used in local development via explicit BRAIN_INGEST_URL env override.
    BRAIN_INGEST_URL: str = field(
        default_factory=lambda: (os.getenv("BRAIN_INGEST_URL") or "https://brain-api:8100").rstrip("/")
    )
    BRAIN_INGEST_PATH: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_PATH", "/v1/ingest/events"))
    BRAIN_INGEST_PRODUCER_ID: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_PRODUCER_ID", "backend"))
    BRAIN_INGEST_TIMEOUT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("BRAIN_INGEST_TIMEOUT_SECONDS", "10"))
    )
    BRAIN_INGEST_BATCH_SIZE: int = field(default_factory=lambda: int(os.getenv("BRAIN_INGEST_BATCH_SIZE", "50")))
    BRAIN_INGEST_MAX_ATTEMPTS: int = field(default_factory=lambda: int(os.getenv("BRAIN_INGEST_MAX_ATTEMPTS", "8")))
    BRAIN_INGEST_RETRY_BASE_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("BRAIN_INGEST_RETRY_BASE_SECONDS", "30"))
    )
    BRAIN_INGEST_DISPATCH_STALE_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("BRAIN_INGEST_DISPATCH_STALE_SECONDS", "300"))
    )
    BRAIN_INGEST_SHARED_SECRET_CURRENT: str = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_SHARED_SECRET_CURRENT", "")
    )
    BRAIN_INGEST_SHARED_SECRET_NEXT: str = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_SHARED_SECRET_NEXT", "")
    )
    BRAIN_INGEST_TLS_ENABLED: bool = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_TLS_ENABLED", "false").lower() == "true"
    )
    BRAIN_INGEST_VERIFY_TLS: bool = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_VERIFY_TLS", "true").lower() == "true"
    )
    BRAIN_INGEST_CA_BUNDLE_PATH: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_CA_BUNDLE_PATH", ""))
    BRAIN_INGEST_CLIENT_CERT_PATH: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_CLIENT_CERT_PATH", ""))
    BRAIN_INGEST_CLIENT_KEY_PATH: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_CLIENT_KEY_PATH", ""))
    BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD: bool = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_REQUIRE_HTTPS_IN_PROD", "true").lower() == "true"
    )
    BRAIN_INGEST_JWT_ALGORITHM: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_ALGORITHM", "HS256"))
    BRAIN_INGEST_JWT_KEY_ID: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_KEY_ID", "local-dev"))
    BRAIN_INGEST_JWT_PRIVATE_KEY: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_PRIVATE_KEY", ""))
    BRAIN_INGEST_JWT_PRIVATE_KEY_PATH: str = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_PRIVATE_KEY_PATH", "")
    )
    # Service-JWT signing secret. Accept either the no-suffix name (legacy) or
    # the rotation-aware "_CURRENT" name that brain-api uses, so a single value
    # set in either env file is honored by both services. Without this fallback,
    # brain-api silently falls back to its dev default and rejects every ingest
    # with 401.
    BRAIN_INGEST_JWT_HS256_SECRET: str = field(
        default_factory=lambda: (
            os.getenv("BRAIN_INGEST_JWT_HS256_SECRET")
            or os.getenv("BRAIN_INGEST_JWT_HS256_SECRET_CURRENT")
            or "dev_brain_ingest_jwt_secret_change_me"
        )
    )
    BRAIN_INGEST_JWT_ISSUER: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_ISSUER", "backend"))
    BRAIN_INGEST_JWT_SUBJECT: str = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_SUBJECT", "service:backend")
    )
    BRAIN_INGEST_JWT_AUDIENCE: str = field(default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_AUDIENCE", "brain-api"))
    BRAIN_INGEST_JWT_ROLES: str = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_ROLES", "brain:ingest:write")
    )
    BRAIN_INGEST_JWT_TTL_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("BRAIN_INGEST_JWT_TTL_SECONDS", "600"))
    )
    BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD: bool = field(
        default_factory=lambda: os.getenv("BRAIN_INGEST_JWT_ALLOW_HS256_IN_PROD", "false").lower() == "true"
    )

    # --- Backend -> Brain READ proxy (user-facing v2 routes) ---
    # Distinct from the ingest bridge above: this is the synchronous read path
    # used by the platform UI ("show me PRS readiness for project X"). The
    # backend mints a short-lived brain-api user JWT signed with the SAME
    # secret brain-api validates with (BRAIN_JWT_SECRET) — the platform JWT
    # cannot be forwarded directly because brain-api uses a different secret
    # and a different claim shape.
    BRAIN_API_URL: str = field(
        default_factory=lambda: (os.getenv("BRAIN_API_URL") or "http://brain-api:8080").rstrip("/")
    )
    BRAIN_API_TIMEOUT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("BRAIN_API_TIMEOUT_SECONDS", "30"))
    )
    BRAIN_API_VERIFY_TLS: bool = field(
        default_factory=lambda: os.getenv("BRAIN_API_VERIFY_TLS", "true").lower() == "true"
    )
    BRAIN_API_REQUIRE_HTTPS_IN_PROD: bool = field(
        default_factory=lambda: os.getenv("BRAIN_API_REQUIRE_HTTPS_IN_PROD", "true").lower() == "true"
    )
    # Falls back to BRAIN_JWT_SECRET (shared with brain-api). Allowing an
    # override lets us key-rotate the read path independently from the
    # ingest path without disturbing brain-api restarts.
    BRAIN_API_USER_JWT_SECRET: str = field(
        default_factory=lambda: os.getenv("BRAIN_API_USER_JWT_SECRET") or os.getenv("BRAIN_JWT_SECRET", "")
    )
    BRAIN_API_USER_JWT_ALGORITHM: str = field(
        default_factory=lambda: os.getenv("BRAIN_API_USER_JWT_ALGORITHM", "HS256")
    )
    BRAIN_API_USER_JWT_AUDIENCE: str = field(
        default_factory=lambda: os.getenv("BRAIN_API_USER_JWT_AUDIENCE", "cognitivtrust-platform")
    )
    BRAIN_API_USER_JWT_ISSUER: str = field(
        default_factory=lambda: os.getenv("BRAIN_API_USER_JWT_ISSUER", "cognitivtrust-platform")
    )
    BRAIN_API_USER_JWT_TTL_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("BRAIN_API_USER_JWT_TTL_SECONDS", "300"))
    )

    # --- File Storage ---
    UPLOAD_DIR: str = field(default_factory=lambda: os.getenv("UPLOAD_DIR", "/data/ai_workspace"))

    # --- GitHub OAuth (platform LOGIN only -- identity scopes) ---
    GH_CLIENT_ID: str = field(default_factory=lambda: os.getenv("GH_CLIENT_ID", ""))
    GH_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("GH_CLIENT_SECRET", ""))

    # --- GitHub App (org integration -- VCS plugin) ---
    GH_APP_ID: str = field(default_factory=lambda: os.getenv("GH_APP_ID", ""))
    GH_APP_PRIVATE_KEY: str = field(default_factory=lambda: os.getenv("GH_APP_PRIVATE_KEY", ""))
    GH_APP_WEBHOOK_SECRET: str = field(default_factory=lambda: os.getenv("GH_APP_WEBHOOK_SECRET", ""))
    GH_APP_SLUG: str = field(default_factory=lambda: os.getenv("GH_APP_SLUG", ""))

    # --- Google OAuth ---
    GOOGLE_CLIENT_ID: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    GOOGLE_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))

    # --- Azure DevOps / Entra OAuth ---
    ADO_CLIENT_ID: str = field(
        default_factory=lambda: (
            os.getenv("ADO_CLIENT_ID") or os.getenv("AZURE_DEVOPS_CLIENT_ID") or os.getenv("AZDO_CLIENT_ID") or ""
        )
    )
    ADO_CLIENT_SECRET: str = field(
        default_factory=lambda: (
            os.getenv("ADO_CLIENT_SECRET")
            or os.getenv("AZURE_DEVOPS_CLIENT_SECRET")
            or os.getenv("AZDO_CLIENT_SECRET")
            or ""
        )
    )
    AZURE_DEVOPS_TENANT_ID: str = field(default_factory=lambda: os.getenv("AZURE_DEVOPS_TENANT_ID", "organizations"))
    AZURE_DEVOPS_REDIRECT_URI: Optional[str] = field(
        default_factory=lambda: os.getenv("AZURE_DEVOPS_REDIRECT_URI") or os.getenv("AZURE_REDIRECT_URI")
    )

    # --- Slack OAuth ---
    SLACK_CLIENT_ID: str = field(default_factory=lambda: os.getenv("SLACK_CLIENT_ID", ""))
    SLACK_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("SLACK_CLIENT_SECRET", ""))
    SLACK_SIGNING_SECRET: str = field(default_factory=lambda: os.getenv("SLACK_SIGNING_SECRET", ""))
    SLACK_BOT_SCOPES: str = field(
        default_factory=lambda: (os.getenv("SLACK_BOT_SCOPES") or "").strip() or _default_slack_bot_scopes()
    )
    # User-token scopes requested during OAuth V2 install.
    # ``groups:write`` lets the installer's user token call conversations.invite
    # to add the bot to private channels automatically.
    SLACK_USER_SCOPES: str = field(
        default_factory=lambda: (
            (os.getenv("SLACK_USER_SCOPES") or "").strip() or "channels:read,groups:read,groups:write"
        )
    )

    # --- Jira OAuth (Cloud) + Webhook ---
    # Atlassian OAuth 2.0 app credentials — used for both Jira Cloud and Confluence Cloud.
    # Create at: https://developer.atlassian.com → OAuth 2.0 Integration
    JIRA_CLIENT_ID: str = field(default_factory=lambda: os.getenv("JIRA_CLIENT_ID", ""))
    JIRA_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("JIRA_CLIENT_SECRET", ""))
    JIRA_OAUTH_CALLBACK_URL: str = field(
        default_factory=lambda: os.getenv(
            "JIRA_OAUTH_CALLBACK_URL",
            (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
            + "/v1/auth/oauth/jira/callback",
        )
    )
    # HMAC-SHA256 secret for verifying inbound Jira Cloud webhooks.
    JIRA_WEBHOOK_SECRET: str = field(default_factory=lambda: os.getenv("JIRA_WEBHOOK_SECRET", ""))

    # --- Confluence OAuth (Cloud) + Webhook ---
    # Confluence Cloud SHARES the Jira OAuth app.
    # Set these only when using a dedicated Confluence-only OAuth app.
    # If empty, JIRA_CLIENT_ID / JIRA_CLIENT_SECRET are used as fallback.
    CONFLUENCE_CLIENT_ID: str = field(default_factory=lambda: os.getenv("CONFLUENCE_CLIENT_ID", ""))
    CONFLUENCE_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("CONFLUENCE_CLIENT_SECRET", ""))
    CONFLUENCE_OAUTH_CALLBACK_URL: str = field(
        default_factory=lambda: os.getenv(
            "CONFLUENCE_OAUTH_CALLBACK_URL",
            (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
            + "/v1/auth/oauth/confluence/callback",
        )
    )
    CONFLUENCE_WEBHOOK_SECRET: str = field(default_factory=lambda: os.getenv("CONFLUENCE_WEBHOOK_SECRET", ""))

    # --- Atlassian Forge App ---
    # The Forge app covers both Jira Cloud and Confluence Cloud using bot-user identity.
    # Register at: https://developer.atlassian.com/console/myapps/ → Create Forge app
    # FORGE_APP_ID: from `forge register` output (ari:cloud:ecosystem::app/<uuid>)
    FORGE_APP_ID: str = field(default_factory=lambda: os.getenv("FORGE_APP_ID", ""))
    # Deprecated: Forge Invocation Tokens are verified with Atlassian JWKS, not a shared secret.
    FORGE_REMOTE_SIGNING_SECRET: str = field(default_factory=lambda: os.getenv("FORGE_REMOTE_SIGNING_SECRET", ""))
    # FORGE_INSTALL_URL: URL shown to customers to install the Forge app (Marketplace or direct)
    FORGE_INSTALL_URL: str = field(default_factory=lambda: os.getenv("FORGE_INSTALL_URL", ""))
    # Atlassian OAuth app (reused for cloud_oauth mode — same app as Jira/Confluence OAuth)
    ATLASSIAN_CLIENT_ID: str = field(
        default_factory=lambda: os.getenv("ATLASSIAN_CLIENT_ID") or os.getenv("JIRA_CLIENT_ID", "")
    )
    ATLASSIAN_CLIENT_SECRET: str = field(
        default_factory=lambda: os.getenv("ATLASSIAN_CLIENT_SECRET") or os.getenv("JIRA_CLIENT_SECRET", "")
    )
    ATLASSIAN_OAUTH_CALLBACK_URL: str = field(
        default_factory=lambda: os.getenv(
            "ATLASSIAN_OAUTH_CALLBACK_URL",
            (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
            + "/v1/auth/oauth/atlassian_forge/callback",
        )
    )

    # --- Linear OAuth ---
    # Create at: https://linear.app/settings → API → OAuth Applications
    # Enable "actor=app" and webhooks on the OAuth app; set the webhook URL to:
    #   https://<API_BASE>/v1/plugins/linear/webhooks  (no org_id query param)
    LINEAR_CLIENT_ID: str = field(default_factory=lambda: os.getenv("LINEAR_CLIENT_ID", ""))
    LINEAR_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("LINEAR_CLIENT_SECRET", ""))
    LINEAR_OAUTH_CALLBACK_URL: str = field(
        default_factory=lambda: os.getenv(
            "LINEAR_OAUTH_CALLBACK_URL",
            (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
            + "/v1/auth/oauth/linear/callback",
        )
    )
    # App-level webhook signing secret from Linear OAuth app settings.
    # Required in production for HMAC-SHA256 webhook verification.
    LINEAR_WEBHOOK_SECRET: str = field(default_factory=lambda: os.getenv("LINEAR_WEBHOOK_SECRET", ""))

    # --- Notion OAuth ---
    # Create at: https://www.notion.so/my-integrations → New Integration (Public type)
    NOTION_CLIENT_ID: str = field(default_factory=lambda: os.getenv("NOTION_CLIENT_ID", ""))
    NOTION_CLIENT_SECRET: str = field(default_factory=lambda: os.getenv("NOTION_CLIENT_SECRET", ""))
    NOTION_OAUTH_CALLBACK_URL: str = field(
        default_factory=lambda: os.getenv(
            "NOTION_OAUTH_CALLBACK_URL",
            (os.getenv("API_BASE_URL") or os.getenv("API_BASE") or "http://localhost/api").rstrip("/")
            + "/v1/auth/oauth/notion/callback",
        )
    )

    # --- Observability ---
    # "logfire" (default/prod) — sends directly to Logfire cloud via Logfire SDK.
    # "otel"    (dev fallback) — ConsoleSpanExporter (stdout) when
    #           OTEL_EXPORTER_OTLP_ENDPOINT is empty, or OTLPSpanExporter
    #           (collector) when the endpoint is set.
    OBSERVABILITY_BACKEND: str = field(default_factory=lambda: os.getenv("OBSERVABILITY_BACKEND", "logfire").lower())
    LOGFIRE_TOKEN: Optional[str] = field(default_factory=lambda: os.getenv("LOGFIRE_TOKEN"))
    LOGFIRE_READ_TOKEN: Optional[str] = field(default_factory=lambda: os.getenv("LOGFIRE_READ_TOKEN"))
    # Optional — set to forward OTEL spans to a collector (e.g. otel-collector:4317).
    # Leave empty to use ConsoleSpanExporter (stdout) in otel mode.
    OTEL_EXPORTER_OTLP_ENDPOINT: str = field(default_factory=lambda: os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", ""))

    # --- Logging ---
    LOG_FORMAT: str = field(default_factory=lambda: os.getenv("LOG_FORMAT", "json").lower())
    LOG_LEVEL: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO").upper())

    # --- App ---
    APP_VERSION: str = field(default_factory=lambda: os.getenv("APP_VERSION", "dev"))

    # --- Feature Flags ---
    # Set FEATURE_API_KEYS=true to expose API key management in the platform.
    # Disabled by default until the feature is production-ready.
    FEATURE_API_KEYS: bool = field(default_factory=lambda: os.getenv("FEATURE_API_KEYS", "false").lower() == "true")
    VITE_PRS_V2_ENABLED: bool = field(default_factory=lambda: env_flag_enabled("VITE_PRS_V2_ENABLED", default=True))
    VITE_PRS_PROJECT_TAB_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("VITE_PRS_PROJECT_TAB_ENABLED", default=True)
    )
    PRS_PLATFORM_ENABLED: bool = field(default_factory=lambda: env_flag_enabled("PRS_PLATFORM_ENABLED", default=True))
    PRS_PLATFORM_UI_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("PRS_PLATFORM_UI_ENABLED", default=True)
    )
    PRS_PLATFORM_TASKS_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("PRS_PLATFORM_TASKS_ENABLED", default=True)
    )
    PRS_PLATFORM_PR_COMMENT_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("PRS_PLATFORM_PR_COMMENT_ENABLED", default=True)
    )
    PRS_PLATFORM_MCP_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("PRS_PLATFORM_MCP_ENABLED", default=True)
    )
    PRS_PLATFORM_CI_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("PRS_PLATFORM_CI_ENABLED", default=True)
    )
    PRS_PLATFORM_BASELINE_SYNC_ENABLED: bool = field(
        default_factory=lambda: env_flag_enabled("PRS_PLATFORM_BASELINE_SYNC_ENABLED", default=True)
    )
    PRS_PLATFORM_CI_SCORE_THRESHOLD: int = field(
        default_factory=lambda: int(os.getenv("PRS_PLATFORM_CI_SCORE_THRESHOLD", "70"))
    )
    PRS_PLATFORM_CI_FAIL_ON_NOT_READY: bool = field(
        default_factory=lambda: os.getenv("PRS_PLATFORM_CI_FAIL_ON_NOT_READY", "true").lower() == "true"
    )
    PRS_PLATFORM_TIMEOUT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("PRS_PLATFORM_TIMEOUT_SECONDS", "10"))
    )
    PRS_PLATFORM_COMMENT_RETRY_LIMIT: int = field(
        default_factory=lambda: int(os.getenv("PRS_PLATFORM_COMMENT_RETRY_LIMIT", "3"))
    )
    PRS_PLATFORM_SERVICE_SUBJECT: str = field(
        default_factory=lambda: os.getenv("PRS_PLATFORM_SERVICE_SUBJECT", "service:prs")
    )

    @property
    def API_PUBLIC_HOST(self) -> str:
        """Hostname (or IP) of the public API, derived from BACKEND_URL.

        Sentry's ``trace_propagation_targets`` accepts plain hostnames or
        regex strings — we strip the scheme and any trailing path so only
        the host (and optional port) is returned.

        Examples:
            https://api.cognitivtrust.com  →  api.cognitivtrust.com
            https://1.2.3.4/api           →  1.2.3.4
            http://localhost/api           →  localhost
        """
        from urllib.parse import urlparse

        parsed = urlparse(self.BACKEND_URL)
        # netloc contains host:port when a non-default port is used.
        return parsed.netloc or parsed.path or "localhost"

    # --- Sentry ---
    SENTRY_DSN: Optional[str] = field(default_factory=lambda: os.getenv("SENTRY_DSN"))
    SENTRY_ENVIRONMENT: str = field(default_factory=lambda: os.getenv("SENTRY_ENVIRONMENT", "production"))
    SENTRY_TRACES_SAMPLE_RATE: float = field(
        default_factory=lambda: float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1"))
    )
    SENTRY_PROFILES_SAMPLE_RATE: float = field(
        default_factory=lambda: float(os.getenv("SENTRY_PROFILES_SAMPLE_RATE", "0.05"))
    )
    SENTRY_SEND_PII: bool = field(default_factory=lambda: os.getenv("SENTRY_SEND_PII", "false").lower() == "true")

    # --- AI observability ---
    AI_CAPTURE_CONTENT: bool = field(
        default_factory=lambda: os.getenv("AI_CAPTURE_CONTENT", "false").lower() in ("1", "true", "yes")
    )

    # --- AI Runtime (LLM router + agent orchestration) ---
    AI_RUNTIME_ORCHESTRATOR: str = field(default_factory=lambda: os.getenv("AI_RUNTIME_ORCHESTRATOR", "langgraph"))
    # Migration complete: all LLM calls unconditionally go through ai_runtime.llm_router.
    # This flag is retained for backward-compatible config validation only; no runtime
    # code checks it.  Default changed to true so new deployments see the correct value.
    AI_LLM_ROUTER_ENABLED: bool = field(
        default_factory=lambda: os.getenv("AI_LLM_ROUTER_ENABLED", "true").lower() in ("1", "true", "yes")
    )
    LLM_PROFILE_ID: str = field(default_factory=lambda: os.getenv("LLM_PROFILE_ID", "default"))
    LLM_PROFILES_PATH: str = field(default_factory=lambda: os.getenv("LLM_PROFILES_PATH", "config/llm_profiles.yaml"))
    LLM_ALLOW_FALLBACK: bool = field(
        default_factory=lambda: os.getenv("LLM_ALLOW_FALLBACK", "true").lower() in ("1", "true", "yes")
    )
    LITELLM_BASE_URL: str = field(default_factory=lambda: os.getenv("LITELLM_BASE_URL", "http://litellm-proxy:4000"))
    LITELLM_MASTER_KEY: Optional[str] = field(default_factory=lambda: os.getenv("LITELLM_MASTER_KEY"))

    # --- LLM Audit Logging ---
    LLM_AUDIT_LOGGING_ENABLED: bool = field(
        default_factory=lambda: os.getenv("LLM_AUDIT_LOGGING_ENABLED", "true").lower() in ("1", "true", "yes")
    )
    LLM_AUDIT_CAPTURE_PROMPT_PREVIEW: bool = field(
        default_factory=lambda: os.getenv("LLM_AUDIT_CAPTURE_PROMPT_PREVIEW", "false").lower() in ("1", "true", "yes")
    )
    LLM_AUDIT_PROMPT_PREVIEW_CHARS: int = field(
        default_factory=lambda: int(os.getenv("LLM_AUDIT_PROMPT_PREVIEW_CHARS", "300"))
    )
    LLM_AUDIT_ALWAYS_LOG_SECURITY: bool = field(
        default_factory=lambda: os.getenv("LLM_AUDIT_ALWAYS_LOG_SECURITY", "true").lower() in ("1", "true", "yes")
    )
    LLM_AUDIT_SAMPLE_RATE: float = field(default_factory=lambda: float(os.getenv("LLM_AUDIT_SAMPLE_RATE", "1.0")))

    # --- LangSmith ---
    LANGSMITH_TRACING: bool = field(
        default_factory=lambda: os.getenv("LANGSMITH_TRACING", "false").lower() in ("1", "true", "yes")
    )
    LANGSMITH_API_KEY: Optional[str] = field(default_factory=lambda: os.getenv("LANGSMITH_API_KEY"))
    LANGSMITH_PROJECT: str = field(default_factory=lambda: os.getenv("LANGSMITH_PROJECT", "cognitivtrust-ai-runtime"))
    LANGSMITH_ENDPOINT: str = field(
        default_factory=lambda: os.getenv("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com")
    )
    LANGSMITH_CAPTURE_CONTENT: bool = field(
        default_factory=lambda: os.getenv("LANGSMITH_CAPTURE_CONTENT", "false").lower() in ("1", "true", "yes")
    )
    LANGSMITH_TAG_ORG_ID: bool = field(
        default_factory=lambda: os.getenv("LANGSMITH_TAG_ORG_ID", "false").lower() in ("1", "true", "yes")
    )

    # --- OTEL sampler ---
    OTEL_TRACES_SAMPLER: str = field(
        default_factory=lambda: os.getenv("OTEL_TRACES_SAMPLER", "parentbased_traceidratio")
    )
    OTEL_TRACES_SAMPLER_ARG: str = field(default_factory=lambda: os.getenv("OTEL_TRACES_SAMPLER_ARG", "0.1"))

    # --- Reporting ---
    SENTRY_API_TOKEN: Optional[str] = field(default_factory=lambda: os.getenv("SENTRY_API_TOKEN"))
    SENTRY_ORG_SLUG: str = field(default_factory=lambda: os.getenv("SENTRY_ORG_SLUG", ""))
    SENTRY_PROJECT_SLUGS: str = field(default_factory=lambda: os.getenv("SENTRY_PROJECT_SLUGS", "backend,frontend"))
    POSTHOG_PROJECT_ID: Optional[str] = field(default_factory=lambda: os.getenv("POSTHOG_PROJECT_ID"))
    POSTHOG_PERSONAL_API_KEY: Optional[str] = field(default_factory=lambda: os.getenv("POSTHOG_PERSONAL_API_KEY"))
    DAILY_DIGEST_RECIPIENTS: str = field(default_factory=lambda: os.getenv("DAILY_DIGEST_RECIPIENTS", ""))
    DAILY_DIGEST_TZ: str = field(default_factory=lambda: os.getenv("DAILY_DIGEST_TZ", "UTC"))
    REPORTS_BUCKET: Optional[str] = field(default_factory=lambda: os.getenv("REPORTS_BUCKET"))

    # --- PostHog ---
    POSTHOG_ENABLED: bool = field(
        default_factory=lambda: os.getenv("POSTHOG_ENABLED", "true").lower() in ("1", "true", "yes")
    )
    POSTHOG_API_KEY: Optional[str] = field(default_factory=lambda: os.getenv("POSTHOG_API_KEY"))
    POSTHOG_HOST: str = field(default_factory=lambda: os.getenv("POSTHOG_HOST", "https://app.posthog.com"))

    @property
    def database_url(self) -> str:
        if self.DATABASE_URL:
            return self.DATABASE_URL
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    @property
    def azure_devops_redirect_uri(self) -> str:
        """Single source of truth for Azure DevOps OAuth redirect_uri."""
        if self.AZURE_DEVOPS_REDIRECT_URI:
            return self.AZURE_DEVOPS_REDIRECT_URI.rstrip("/")
        return f"{self.BACKEND_URL}/auth/oauth/azure_devops/callback"

    def __post_init__(self) -> None:
        _valid_modes = {"cloud", "on_prem"}
        if self.DEPLOYMENT_MODE not in _valid_modes:
            raise ValueError(
                f"Invalid DEPLOYMENT_MODE '{self.DEPLOYMENT_MODE}'. Must be one of: {sorted(_valid_modes)}"
            )
        if self.DEPLOYMENT_MODE == "cloud":
            if not self.NOTION_CLIENT_ID or not self.NOTION_CLIENT_SECRET:
                _cfg_logger.warning(
                    "DEPLOYMENT_MODE=cloud but NOTION_CLIENT_ID/NOTION_CLIENT_SECRET are not set. "
                    "Notion OAuth will return 500 until these are configured."
                )
            if not self.LINEAR_CLIENT_ID or not self.LINEAR_CLIENT_SECRET:
                _cfg_logger.warning(
                    "DEPLOYMENT_MODE=cloud but LINEAR_CLIENT_ID/LINEAR_CLIENT_SECRET are not set. "
                    "Linear OAuth connect will fail until these are configured."
                )

    @property
    def is_on_prem(self) -> bool:
        """Convenience check — True when running in on-prem mode."""
        return self.DEPLOYMENT_MODE == "on_prem"

    def require_jwt_secret(self) -> str:
        if not self.JWT_SECRET:
            raise RuntimeError("JWT_SECRET must be set")
        return self.JWT_SECRET


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
