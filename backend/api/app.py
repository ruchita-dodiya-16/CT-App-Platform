"""
Main FastAPI application - CognitivTrust Platform API.

All routes are served under /v1/* — no legacy unversioned endpoints.
"""

import os
import secrets
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.docs import get_redoc_html, get_swagger_ui_html
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from api.v1.middleware.rate_limit import RateLimitMiddleware
from api.v1.routes.admin import router as v1_admin_router
from api.v1.routes.agent_actions import router as v1_agent_actions_router
from api.v1.routes.api_keys import router as v1_api_keys_router
from api.v1.routes.atlassian_gdpr import router as v1_atlassian_gdpr_router
from api.v1.routes.auth import router as v1_auth_router
from api.v1.routes.brain_ask import router as v1_brain_ask_router
from api.v1.routes.brain_proxy import router as v1_brain_proxy_router
from api.v1.routes.compliance import router as v1_compliance_router
from api.v1.routes.dashboard import router as v1_dashboard_router
from api.v1.routes.documents import router as v1_documents_router
from api.v1.routes.governance import router as v1_governance_router
from api.v1.routes.governance_changes import router as v1_governance_changes_router
from api.v1.routes.leads import router as v1_leads_router
from api.v1.routes.mcp_security import router as v1_mcp_security_router
from api.v1.routes.metrics import router as v1_metrics_router
from api.v1.routes.organizations import router as v1_org_router
from api.v1.routes.platform_admin import router as v1_platform_admin_router
from api.v1.routes.plugins import router as v1_plugins_router
from api.v1.routes.project_links import router as v1_project_links_router
from api.v1.routes.projects import router as v1_projects_router
from api.v1.routes.provenance import router as v1_provenance_router
from api.v1.routes.prs import router as v1_prs_router
from api.v1.routes.reports import router as v1_reports_router
from api.v1.routes.sca_intelligence import router as v1_sca_intelligence_router
from api.v1.routes.usage import router as v1_usage_router
from api.v2.routes.prs_proxy import router as v2_prs_router
from observability import setup_observability
from observability.middleware import ObservabilityMiddleware
from observability.tracing import instrument_fastapi_app

load_dotenv()

import ai_runtime.tools  # noqa: F401 — register agent tools for API-triggered analysis

setup_observability("ct-backend")

SESSION_SECRET = os.getenv("SESSION_SECRET") or "dev_session_secret_change_me"

_session_same_site = (os.getenv("SESSION_SAME_SITE", "lax") or "lax").lower()
if _session_same_site not in ("lax", "strict", "none"):
    _session_same_site = "lax"
_session_https_only = os.getenv("SESSION_HTTPS_ONLY", "").lower() in (
    "1",
    "true",
    "yes",
)
if _session_same_site == "none":
    _session_https_only = True
_session_domain = os.getenv("SESSION_COOKIE_DOMAIN") or None
if _session_domain == "":
    _session_domain = None
try:
    _session_max_age = int(os.getenv("SESSION_MAX_AGE", "1209600"))
except ValueError:
    _session_max_age = 1209600


@asynccontextmanager
async def _lifespan(app: FastAPI):
    import logging

    from ai_runtime.config import validate_at_startup
    from ai_runtime.telemetry import setup_langsmith
    from core.redis_pool import close_async_pool
    from plugins.registry import PluginRegistry
    from services.organization_service import OrganizationService

    # Configure LangSmith tracing so token/cost data appears in the LangSmith UI.
    # setup_langsmith() is a no-op when LANGSMITH_TRACING is false or unset.
    setup_langsmith()

    # Validate LLM profile configuration early so misconfigured deployments fail fast.
    try:
        validate_at_startup()
        logging.getLogger("startup").info("LLM profile configuration validated successfully")
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("startup").warning("LLM profile validation warning (non-fatal): %s", exc)

    PluginRegistry.discover_and_register()

    # Ensure all existing orgs have up-to-date system roles. This is idempotent
    # and safe to run on every startup -- it only touches is_system=True roles.
    try:
        result = OrganizationService.sync_all_system_roles()
        logging.getLogger("startup").info(
            "System role sync complete: orgs=%d updated=%d created=%d",
            result["orgs"],
            result["updated"],
            result["created"],
        )
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("startup").warning("System role sync failed: %s", exc)

    # Sync rate-limit configs on every startup so new DEFAULT_CONFIGS (updated
    # patterns, priorities, or new rules) are applied to any existing Redis data
    # immediately — with no data loss and no stale structural fields.
    # Counter keys from the previous key format expire naturally (TTL ≤ 60 s).
    try:
        from services.rate_limit_service import RateLimitService

        RateLimitService.startup_sync()
        logging.getLogger("startup").info("Rate-limit config sync complete")
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("startup").warning("Rate-limit config sync failed: %s", exc)

    yield
    # Graceful shutdown — close async Redis pool to avoid resource leaks
    await close_async_pool()


# When the API is served behind the reverse proxy in path-based mode the
# public URL is `https://<host>/api/*` while the proxy strips `/api` before
# forwarding, so the backend still serves routes at their declared `/...`
# paths. We expose the public prefix to the OpenAPI schema via `servers=[...]`
# so Swagger UI's "Try it out" hits the right URL, and we reference the
# prefixed URL explicitly in the Swagger HTML (see `_public_openapi_url`
# below).
#
# We intentionally do **NOT** pass `root_path=` to the FastAPI constructor.
# With `root_path="/api"` set, Starlette's sub-app `Mount` (used by
# `StaticFiles`) effectively lives at `/api/<mount_path>` — which collides
# with the proxy that has already stripped `/api`, causing every asset under
# `/static/*` (plugin icons, etc.) to 404. Keeping `root_path` empty lets
# route matching stay perfectly aligned with what the proxy forwards.
#
# In domain-mode (api.domain.com at the root) leave API_ROOT_PATH unset.
_API_ROOT_PATH = os.getenv("API_ROOT_PATH", "")
_API_SERVERS = [{"url": _API_ROOT_PATH, "description": "Path-based proxy mount"}] if _API_ROOT_PATH else None

# ---------------------------------------------------------------------------
# Swagger / ReDoc / openapi.json authentication
# ---------------------------------------------------------------------------
# The interactive API docs describe every endpoint, schema, and operation —
# they are sensitive and must not be publicly reachable. We disable the
# auto-mounted docs routes and register our own under HTTP basic auth.
#
# Credentials are read from the environment (wire in docker-compose / .env):
#   API_DOCS_USER      default: "docs"
#   API_DOCS_PASSWORD  REQUIRED — if unset/empty, docs are disabled (404)
#
# Fail-closed: a misconfigured deployment returns 404 rather than exposing
# the schema without a credential. Local dev sets both via
# docker-compose.dev.yml so the UX is unchanged for developers.
# ---------------------------------------------------------------------------
_API_DOCS_USER = os.getenv("API_DOCS_USER", "docs")
_API_DOCS_PASSWORD = os.getenv("API_DOCS_PASSWORD", "")
_API_DOCS_ENABLED = bool(_API_DOCS_PASSWORD)

app = FastAPI(
    title="CognitivTrust Platform API",
    description="Invisible Security Layer — IDE-native security platform with RBAC",
    version="1.0.0",
    lifespan=_lifespan,
    # `servers` (not `root_path`) advertises the public URL prefix. See the
    # comment on `_API_ROOT_PATH` above for why `root_path` is avoided.
    servers=_API_SERVERS,
    # Auto-mounted docs disabled — re-registered below behind basic auth when
    # API_DOCS_PASSWORD is configured. openapi_url=None also hides the schema.
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    openapi_tags=[
        {"name": "Health", "description": "Health check endpoints"},
        {"name": "Admin", "description": "API version, rate-limit management, platform admin"},
        {"name": "Auth", "description": "Authentication and authorization"},
        {"name": "Organizations", "description": "Organization management"},
        {"name": "Governance", "description": "AI agent governance, policy enforcement, audit trails"},
        {
            "name": "MCP Security",
            "description": "MCP Security Layer tools for secure intent, plan, diff, and decision flows",
        },
        {"name": "Plugins", "description": "Unified plugin API — VCS, IDE, Chat, Ticket, and Deployment integrations"},
        {"name": "Documents", "description": "Organization document management"},
        {"name": "Project External Links", "description": "Project external document references"},
        {"name": "Usage", "description": "Usage limits and consumption tracking"},
        {"name": "API Keys", "description": "API key management for external integrations"},
        {"name": "Projects", "description": "Multi-repo project management"},
        {"name": "Leads", "description": "Lead capture from marketing website"},
        {"name": "Internal Reports", "description": "Internal admin endpoints for daily digest and reporting"},
    ],
)

instrument_fastapi_app(app)

# ---------- Protected API docs ----------

if _API_DOCS_ENABLED:
    _docs_security = HTTPBasic(realm="CognitivTrust API docs")

    def _require_docs_auth(
        creds: HTTPBasicCredentials = Depends(_docs_security),
    ) -> None:
        # Constant-time comparison to avoid user/password timing leaks.
        user_ok = secrets.compare_digest(
            creds.username.encode("utf-8"),
            _API_DOCS_USER.encode("utf-8"),
        )
        pass_ok = secrets.compare_digest(
            creds.password.encode("utf-8"),
            _API_DOCS_PASSWORD.encode("utf-8"),
        )
        if not (user_ok and pass_ok):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials",
                headers={
                    "WWW-Authenticate": ('Basic realm="CognitivTrust API docs"'),
                },
            )

    # Public URL of the spec — includes the proxy prefix so the browser
    # fetches /api/openapi.json when the backend is mounted at /api.
    _public_openapi_url = f"{_API_ROOT_PATH}/openapi.json"

    @app.get("/openapi.json", include_in_schema=False)
    def _protected_openapi(
        _: None = Depends(_require_docs_auth),
    ) -> JSONResponse:
        return JSONResponse(app.openapi())

    @app.get("/docs", include_in_schema=False)
    def _protected_swagger(_: None = Depends(_require_docs_auth)):
        return get_swagger_ui_html(
            openapi_url=_public_openapi_url,
            title=f"{app.title} — Swagger UI",
        )

    @app.get("/redoc", include_in_schema=False)
    def _protected_redoc(_: None = Depends(_require_docs_auth)):
        return get_redoc_html(
            openapi_url=_public_openapi_url,
            title=f"{app.title} — ReDoc",
        )


# ---------- Global exception handlers ----------


@app.exception_handler(Exception)
async def platform_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Convert PlatformError subclasses into structured JSON responses.

    Falls through to FastAPI's default handler for non-PlatformError exceptions.
    """
    from core.exceptions import PlatformError

    if isinstance(exc, PlatformError):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error_code": exc.error_code,
                "detail": str(exc),
                "details": exc.details,
            },
        )
    # Re-raise for FastAPI's default 500 handler
    raise exc


# ---------- CORS ----------

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:8080").rstrip("/")
WEBSITE_URL = os.getenv("WEBSITE_URL", "http://localhost:3000").rstrip("/")

origins = [
    # Platform app (configured via env)
    FRONTEND_URL,
    # Marketing website (configured via env)
    WEBSITE_URL,
    # Production hardcoded origins
    "https://cognitivtrust.com",
    "https://www.cognitivtrust.com",
    "https://app.cognitivtrust.com",
]
if os.getenv("DOMAIN_PLATFORM"):
    origins.append(os.getenv("DOMAIN_PLATFORM"))
if os.getenv("DOMAIN_WEBSITE"):
    origins.append(os.getenv("DOMAIN_WEBSITE"))
if os.getenv("DOMAIN_API"):
    origins.append(os.getenv("DOMAIN_API"))
if os.getenv("DOMAIN_MCP"):
    origins.append(os.getenv("DOMAIN_MCP"))
if os.getenv("PUBLIC_IP"):
    origins.append(f"https://{os.getenv('PUBLIC_IP')}")
if os.getenv("DEBUG"):
    origins.append("http://localhost")
    origins.append("http://localhost:8080")
    origins.append("http://localhost:5173")  # Vite dev server
    origins.append("http://localhost:3000")
    origins.append("http://localhost:7001")

# EXTRA_CORS_ORIGINS — comma-separated list of additional allowed origins.
# Use to add a dynamic ngrok / tunnel URL without changing FRONTEND_URL.
# Example: EXTRA_CORS_ORIGINS=https://abc123.ngrok.io,https://other.loca.lt
_extra = os.getenv("EXTRA_CORS_ORIGINS", "")
for _origin in _extra.split(","):
    _origin = _origin.strip().rstrip("/")
    if _origin:
        origins.append(_origin)

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # With allow_credentials=True a wildcard expose list is bad practice (and
    # browsers may ignore it). Enumerate only the response headers the SPA
    # actually reads.
    expose_headers=[
        "Content-Disposition",
        "Content-Length",
        "X-Request-ID",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
        "Retry-After",
    ],
)

# ---------- Session ----------

app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="ct_session",
    max_age=_session_max_age,
    path="/",
    same_site=_session_same_site,  # type: ignore[arg-type]
    https_only=_session_https_only,
    domain=_session_domain,
)

# ---------- Rate Limiting ----------

RATE_LIMIT_ENABLED = os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
app.add_middleware(RateLimitMiddleware, enabled=RATE_LIMIT_ENABLED)

# ---------- Observability ----------
# Must be registered LAST so it is the outermost middleware (ASGI: last-added = outermost).
# This ensures every request — including those rejected by rate limiting (429) — gets a
# request-id, trace-id, and Sentry scope tags before any inner middleware runs.

app.add_middleware(ObservabilityMiddleware)

# ---------- Health ----------


@app.get("/health", tags=["Health"])
def health():
    from api.v1.routes.admin import API_VERSION, PLATFORM_VERSION

    return {"ok": True, "status": "running", "api_version": API_VERSION, "platform_version": PLATFORM_VERSION}


@app.get("/", tags=["Health"])
def root():
    from api.v1.routes.admin import API_VERSION, PLATFORM_VERSION

    return {
        "name": "CognitivTrust Platform API",
        "api_version": API_VERSION,
        "platform_version": PLATFORM_VERSION,
        "docs": "/docs",
        "health": "/health",
        "version_info": "/v1/admin/version",
    }


# ---------- Static Files ----------

_static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")
if os.path.isdir(_static_dir):
    app.mount(
        "/static",
        StaticFiles(directory=_static_dir),
        name="static",
    )

# ---------- V1 Routers ----------
#
# Most client-facing routes live under /v1/*.  Some APIRouter modules bake
# /v1 into their own prefix (auth, governance config/telemetry, compliance,
# provenance, atlassian).  The rest use relative prefixes and are mounted
# below with _V1_API_PREFIX.  Legacy unprefixed paths (/usage, /project-analysis,
# /platform-admin, …) stay at the root for callers that never adopted /v1.

_V1_API_PREFIX = "/v1"

# Routers whose APIRouter prefix already starts with /v1
app.include_router(v1_auth_router, tags=["Auth"])
app.include_router(v1_governance_router, tags=["Governance"])
app.include_router(v1_compliance_router, tags=["Compliance"])
app.include_router(v1_provenance_router, tags=["Provenance"])
app.include_router(v1_atlassian_gdpr_router, tags=["Atlassian GDPR"])

# Mounted under /v1 (frontend + tests call /v1/<resource>/…)
app.include_router(v1_admin_router, prefix=_V1_API_PREFIX, tags=["Admin"])
app.include_router(v1_org_router, prefix=_V1_API_PREFIX, tags=["Organizations"])
app.include_router(v1_governance_changes_router, prefix=_V1_API_PREFIX, tags=["Governance"])
app.include_router(v1_plugins_router, prefix=_V1_API_PREFIX, tags=["Plugins"])
app.include_router(v1_documents_router, prefix=_V1_API_PREFIX, tags=["Documents"])
app.include_router(v1_dashboard_router, prefix=_V1_API_PREFIX, tags=["Dashboard"])
app.include_router(v1_metrics_router, prefix=_V1_API_PREFIX, tags=["Metrics"])

# Unversioned routes (frontend still calls these without /v1)
if os.getenv("MCP_SECURITY_V1_ENABLED", "false").strip().lower() == "true":
    app.include_router(v1_mcp_security_router, tags=["MCP Security"])
app.include_router(v1_sca_intelligence_router, tags=["MCP Security"])
app.include_router(v1_project_links_router, tags=["Project External Links"])
app.include_router(v1_usage_router, tags=["Usage"])
app.include_router(v1_api_keys_router, tags=["API Keys"])
app.include_router(v1_projects_router, tags=["Projects"])
app.include_router(v1_prs_router, tags=["PRS"])
app.include_router(v1_platform_admin_router, tags=["Platform Admin"])
app.include_router(v1_leads_router, tags=["Leads"])
app.include_router(v1_reports_router, tags=["Internal Reports"])
app.include_router(v1_agent_actions_router, tags=["Agent Actions"])
app.include_router(v1_brain_ask_router, tags=["Brain Ask"])
app.include_router(v1_brain_proxy_router, tags=["Brain Proxy"])

# ---------- V2 Routers (read-side proxies to brain-api) ----------
# Mounted as a single catch-all so brain-api can add new /v2/* endpoints
# without requiring platform-side changes. See
# `services.brain_bridge.read_proxy` for auth + forwarding policy.
app.include_router(v2_prs_router, tags=["PRS"])

# ---------- Entry point ----------

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host="0.0.0.0",  # nosec B104 — match container CMD; bind all interfaces inside the network namespace
        port=8000,
        timeout_keep_alive=900,
        timeout_graceful_shutdown=30,
        log_level="debug",
    )
