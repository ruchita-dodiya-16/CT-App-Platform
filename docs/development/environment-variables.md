---
title: Environment Variables Reference
tags: [environment, configuration, env, secrets, oauth, database, redis, deployment, plugins, testing, webhook, dev-mode]
---

# Environment Variables Reference

This page lists every environment variable the platform reads, grouped by category, with notes on which deployment mode each applies to.

**Deployment modes** referenced throughout this page:

| Mode | Description | Key indicator |
|------|-------------|---------------|
| **`local`** | Full stack via nginx proxy on localhost — default for all local dev | `API_BASE=http://localhost/api` |
| **`vm-ip`** | VM deployment, IP-only, self-signed cert | `API_BASE=https://<ip>/api` |
| **`vm-domain`** | VM deployment with real domain + Let's Encrypt | `API_BASE=https://api.yourdomain.com` |

!!! note "No direct port access"
    The local stack always runs behind nginx. The backend API is reached at `http://localhost/api` — **not** `http://localhost:8000`. Direct port access is not used.

---

## Variable Classification — Service & Timing

Quick-reference for every variable: which service reads it, and whether it is required at **image build time** (baked into the artifact) or only at **runtime** (read when the container starts or the process boots).

| Legend | Meaning |
|--------|---------|
| 🏗 **Build-time** | Value is embedded during `docker build`. Changing it requires a new image. |
| ⚡ **Runtime** | Value is read at container/process start. Change it in `.env` and restart — no rebuild. |
| 📦 **Compose-only** | Controls Docker Compose behaviour; never read by application code. |

### Orchestration & Image Control

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `COMPOSE_FILE` | _host / compose_ | 📦 Compose-only | Selects which overlay files are merged. |
| `COMPOSE_PROFILES` | _host / compose_ | 📦 Compose-only | Enables optional service profiles (e.g. `prod` for cloudsql-proxy). |
| `IMAGE_REGISTRY` | _host / compose_ | 📦 Compose-only | Registry prefix for pre-built images (`ghcr.io/cognitivtrust`). |
| `IMAGE_TAG` | _host / compose_ | 📦 Compose-only | Image tag to pull/run. Pin to a versioned tag in production. |

### Core Secrets (all services share these at runtime)

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `JWT_SECRET` | backend, celery-* | ⚡ Runtime | Signs all JWTs. Rotating invalidates active sessions. |
| `ENCRYPTION_KEY` | backend, celery-* | ⚡ Runtime | AES-256-GCM for stored credentials. Never rotate without migrating data. |
| `SESSION_SECRET` | backend | ⚡ Runtime | Signs OAuth state tokens. Rotating breaks in-progress logins. |

### URL Configuration

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `API_BASE` | backend, celery-* | ⚡ Runtime | Public API URL — used for OAuth redirect URIs and VCS webhook registration. |
| `FRONTEND_URL` | backend | ⚡ Runtime | Where OAuth redirects the user after login. |
| `MCP_GATEWAY_URL` | backend | ⚡ Runtime | MCP gateway public URL for integrations. |
| `VITE_API_BASE_URL` | frontend | ⚡ Runtime | Injected into `window._env_` by `docker-entrypoint.sh` — no rebuild needed. |

### Database

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `DB_HOST` | backend, celery-* | ⚡ Runtime | |
| `DB_PORT` | backend, celery-* | ⚡ Runtime | |
| `DB_NAME` | backend, celery-* | ⚡ Runtime | |
| `DB_USER` | backend, celery-* | ⚡ Runtime | |
| `DB_PASSWORD` | backend, celery-* | ⚡ Runtime | |
| `DATABASE_URL` | backend, celery-* | ⚡ Runtime | Full override; auto-constructed from above when not set. |
| `CLOUDSQL_INSTANCE` | cloudsql-proxy | ⚡ Runtime | GCP Cloud SQL connection name. Required when `COMPOSE_PROFILES=prod`. |

### Message Bus

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `REDIS_URL` | backend, celery-* | ⚡ Runtime | |
| `RABBITMQ_URL` | backend, celery-* | ⚡ Runtime | AMQP broker URL. |
| `RABBITMQ_USER` | rabbitmq | ⚡ Runtime | Admin username for the RabbitMQ management UI. |
| `RABBITMQ_PASSWORD` | rabbitmq | ⚡ Runtime | |
| `WEB_CONCURRENCY` | backend | ⚡ Runtime | Uvicorn worker count. Default `1`; set `2–4` in production. |

### Observability & Logging

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `LOG_LEVEL` | backend, celery-* | ⚡ Runtime | |
| `LOG_FORMAT` | backend, celery-* | ⚡ Runtime | `json` (prod) or `text` (dev). |
| `ENVIRONMENT` | backend, celery-* | ⚡ Runtime | OTel span resource tag (`development`, `staging`, `production`). |
| `APP_VERSION` | backend, celery-* | ⚡ Runtime | Release version string for Sentry. |
| `OBSERVABILITY_BACKEND` | backend | ⚡ Runtime | `logfire` (prod default) or `otel` (dev fallback). |
| `LOGFIRE_TOKEN` | backend | ⚡ Runtime | Required when `OBSERVABILITY_BACKEND=logfire`. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | backend | ⚡ Runtime | Optional. When set and `OBSERVABILITY_BACKEND=otel`, sends spans to the OTLP endpoint (e.g. `http://otel-collector:4317`). When empty, spans go to stdout via `ConsoleSpanExporter`. |
| `OTEL_TRACES_SAMPLER` | backend | ⚡ Runtime | OTel sampler strategy. |
| `OTEL_TRACES_SAMPLER_ARG` | backend | ⚡ Runtime | Sampling ratio (0.0–1.0). |
| `AI_CAPTURE_CONTENT` | backend | ⚡ Runtime | Captures full prompt/response in spans. Never enable in prod with customer data. |
| `SENTRY_DSN` | backend, celery-* | ⚡ Runtime | Backend Sentry DSN. |
| `SENTRY_ENVIRONMENT` | backend, celery-* | ⚡ Runtime | Sentry env tag. |
| `SENTRY_TRACES_SAMPLE_RATE` | backend | ⚡ Runtime | |
| `SENTRY_PROFILES_SAMPLE_RATE` | backend | ⚡ Runtime | |
| `POSTHOG_ENABLED` | backend | ⚡ Runtime | |
| `POSTHOG_API_KEY` | backend | ⚡ Runtime | Server-side PostHog key. |
| `POSTHOG_HOST` | backend | ⚡ Runtime | |

### Frontend Variables (Vite SPA)

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `VITE_APP_BASE_PATH` | frontend | 🏗 **Build-time** | **Only build-time frontend var.** Hardcoded to `/app/` in `Dockerfile.prod`. Change only when switching proxy mode (IP→domain). |
| `VITE_API_BASE_URL` | frontend | ⚡ Runtime | Injected via `docker-entrypoint.sh` → `window._env_`. |
| `VITE_APP_VERSION` | frontend | ⚡ Runtime | Sentry release tag for the browser SDK. |
| `VITE_SENTRY_DSN` | frontend | ⚡ Runtime | |
| `VITE_SENTRY_ENVIRONMENT` | frontend | ⚡ Runtime | |
| `VITE_SENTRY_TRACES_SAMPLE_RATE` | frontend | ⚡ Runtime | |
| `VITE_SENTRY_PROFILES_SAMPLE_RATE` | frontend | ⚡ Runtime | |
| `VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE` | frontend | ⚡ Runtime | |
| `VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE` | frontend | ⚡ Runtime | |
| `VITE_POSTHOG_API_KEY` | frontend | ⚡ Runtime | |
| `VITE_POSTHOG_HOST` | frontend | ⚡ Runtime | |
| `VITE_POSTHOG_ENABLED` | frontend | ⚡ Runtime | |

### Website Variables (Next.js)

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `NEXT_PUBLIC_API_URL` | website | 🏗 **Build-time** | Baked into the Next.js static export. Requires rebuild to change. |
| `NEXT_PUBLIC_PLATFORM_URL` | website | 🏗 **Build-time** | "Open App" link target. Must match `VITE_APP_BASE_PATH`. |

### Daily Digest / Reporting

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `SENTRY_API_TOKEN` | celery-beat | ⚡ Runtime | Read-only org-scoped token for digest Sentry queries. |
| `SENTRY_ORG_SLUG` | celery-beat | ⚡ Runtime | |
| `SENTRY_PROJECT_SLUGS` | celery-beat | ⚡ Runtime | Comma-separated project slugs. Default: `backend,frontend`. |
| `POSTHOG_PROJECT_ID` | celery-beat | ⚡ Runtime | PostHog numeric project ID for HogQL queries. |
| `POSTHOG_PERSONAL_API_KEY` | celery-beat | ⚡ Runtime | PostHog personal key with Query-Read permission. |
| `DAILY_DIGEST_RECIPIENTS` | celery-beat | ⚡ Runtime | Comma-separated recipient emails. |
| `DAILY_DIGEST_TZ` | celery-beat | ⚡ Runtime | IANA tz string for 08:00 digest schedule (e.g. `America/New_York`). |
| `REPORTS_BUCKET` | celery-beat | ⚡ Runtime | S3 bucket for rendered reports. Falls back to `volumes/reports/` when empty. |

### SSL / Domain (Proxy)

| Variable | Service(s) | When | Notes |
|----------|-----------|------|-------|
| `DOMAIN_API` | proxy | ⚡ Runtime | Leave empty for IP/self-signed mode. |
| `DOMAIN_APP` | proxy | ⚡ Runtime | |
| `DOMAIN_WEBSITE` | proxy | ⚡ Runtime | |
| `DOMAIN_MCP` | proxy | ⚡ Runtime | |
| `CERTBOT_EMAIL` | proxy | ⚡ Runtime | Required when any `DOMAIN_*` is set. |

---

## Local Tunneling (ngrok) — OAuth + CORS Setup

When you need to test OAuth logins or receive webhooks on your local machine, you need a public HTTPS URL that forwards to your local backend. The standard tool for this is **ngrok**.

Two things need to be configured for ngrok to work correctly:

1. **OAuth redirect URI** — the backend builds callback URLs from `API_BASE`. Set `API_BASE` to your ngrok URL so the OAuth flow redirects back through the tunnel.
2. **CORS allowlist** — the frontend origin (`http://localhost:8080` or `http://localhost:5173`) must be in the backend's allowed origins list. Add any non-standard origins via `EXTRA_CORS_ORIGINS`.

### Step-by-step ngrok setup

```bash
# 1. Start a tunnel to the nginx proxy (port 80 — the proxy fronts everything)
ngrok http 80
# Note the HTTPS URL: https://abc123.ngrok.io
```

```bash
# 2. In .env — set the ngrok URL as API_BASE
API_BASE=https://abc123.ngrok.io

# VITE_API_BASE_URL tells the frontend where to send API requests.
# If your frontend is at localhost:8080 and you want it hitting the
# backend via ngrok (e.g. to test OAuth), set this too.
VITE_API_BASE_URL=https://abc123.ngrok.io

# EXTRA_CORS_ORIGINS — add any origin that the browser uses to load
# your frontend. This is separate from API_BASE so you don't have to
# move the whole origin structure to ngrok.
EXTRA_CORS_ORIGINS=http://localhost:8080,http://localhost:5173

# Keep FRONTEND_URL pointing to localhost — this is where OAuth
# sends the user after login completes.
FRONTEND_URL=http://localhost:8080
```

```bash
# 3. Register the new OAuth callback URL in your provider dashboard.
#    The URL is: https://abc123.ngrok.io/v1/auth/oauth/<provider>/callback
#
#    GitHub: Settings → Developer settings → OAuth Apps → your app → Update callback URL
#    Google: console.cloud.google.com → APIs & Services → Credentials → your OAuth client
#    Azure:  app.vsaex.visualstudio.com/app/register → Edit → Authorization callback URL
```

```bash
# 4. Restart services — VITE_API_BASE_URL is a runtime variable, so
#    no frontend rebuild is needed. Just restart to regenerate env.js.
docker compose up -d --no-deps backend frontend
```

```bash
# 5. Verify CORS and connectivity
curl -s -o /dev/null -w "%{http_code}" \
  -H "Origin: http://localhost:8080" \
  https://abc123.ngrok.io/health
# Expected: 200

# Check that the CORS header is present
curl -si https://abc123.ngrok.io/health \
  -H "Origin: http://localhost:8080" | grep -i access-control
# Expected: access-control-allow-origin: http://localhost:8080
```

> **ngrok free tier gotcha:** ngrok shows a browser interstitial page on first visit. API requests get blocked by this. Add the `ngrok-skip-browser-warning: true` header to bypass it:
> ```bash
> curl -H "ngrok-skip-browser-warning: true" https://abc123.ngrok.io/health
> ```
> For the frontend, add this header globally in your API client, or use a paid ngrok account / a static ngrok domain.

### What each variable controls in the ngrok flow

| Variable | What it controls | Ngrok value |
|----------|-----------------|-------------|
| `API_BASE` | OAuth callback URL (`{API_BASE}/v1/auth/oauth/*/callback`) and VCS webhook registration URL | `https://abc123.ngrok.io` |
| `VITE_API_BASE_URL` | Where the frontend SPA sends all API requests (runtime — restart frontend to apply) | `https://abc123.ngrok.io` |
| `FRONTEND_URL` | Where OAuth redirects the user after login completes | `http://localhost:8080` (keep as-is) |
| `EXTRA_CORS_ORIGINS` | Additional origins the backend accepts. Add your frontend's localhost origin here. | `http://localhost:8080,http://localhost:5173` |
| `DEV_WEBHOOK_URL` | Override webhook registration URL for VCS plugins only (alternative to `API_BASE`) | `https://abc123.ngrok.io` |

### Why `EXTRA_CORS_ORIGINS` instead of changing `FRONTEND_URL`

`FRONTEND_URL` controls where OAuth sends the user after login — it must be a real, reachable URL. If you set it to the ngrok URL, OAuth redirects land on the ngrok tunnel, which adds latency and breaks when the tunnel restarts. Keeping `FRONTEND_URL=http://localhost:8080` means OAuth always redirects to your local browser. `EXTRA_CORS_ORIGINS` is separate — it just tells the backend "also accept requests from these origins", without affecting redirect behaviour.

### Using Vite dev server (`npm run dev`) instead of Docker

When running the frontend natively with `npm run dev`, it starts on port **5173** by default. This origin is now included in the debug allowlist automatically (when `DEBUG=true`), so you don't need to add it to `EXTRA_CORS_ORIGINS` — just set `DEBUG=true` in `.env`.

```bash
# For native frontend + Docker backend setup, set in .env:
DEBUG=true
API_BASE=https://abc123.ngrok.io
VITE_API_BASE_URL=https://abc123.ngrok.io
FRONTEND_URL=http://localhost:5173

# Then run the frontend natively:
cd frontend && npm install && npm run dev
```

---

## Required Secrets

These must be set before starting. Generate them once and keep them stable — rotating these values breaks existing sessions and encrypted credentials.

| Variable | Description | How to generate |
|----------|-------------|----------------|
| `JWT_SECRET` | Signs all JWTs. Must be stable — rotating invalidates all active sessions. | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `ENCRYPTION_KEY` | AES-256-GCM key for stored integration credentials. **Never rotate without migrating credentials first.** | `python -c "import secrets; print(secrets.token_hex(32))"` |
| `SESSION_SECRET` | Signs OAuth `state` JWTs (login flow). Rotating breaks in-progress OAuth sessions. | `python -c "import secrets; print(secrets.token_hex(32))"` |

---

## Compose File Selection

| Variable | Default | Description |
|----------|---------|-------------|
| `COMPOSE_FILE` | `docker-compose.yml:docker-compose.dev.yml` | Controls which compose files Docker Compose loads. Dev overlay adds local PostgreSQL, **publishes `mcp-gateway` on the host** (see `MCP_GATEWAY_HOST_PORT`), MkDocs, and bind mounts. Set to `docker-compose.yml:docker-compose.prod.yml` for production. |
| `COMPOSE_PROFILES` | _(empty)_ | Set to `prod` to enable the `cloudsql-proxy` sidecar for GCP Cloud SQL. |

### Host ports from `docker-compose.dev.yml`

| Variable | Default | Description |
|----------|---------|-------------|
| `MCP_GATEWAY_HOST_PORT` | `7001` | *(Deprecated)* Previously used to expose the MCP gateway on the host. Now all traffic should go through the proxy. |

---

## Image Registry

| Variable | Default | Description |
|----------|---------|-------------|
| `IMAGE_REGISTRY` | _(empty — uses locally built images)_ | Set to `ghcr.io/cognitivtrust` to pull pre-built images from GHCR. |
| `IMAGE_TAG` | `latest` | Image tag to pull/run. Use `develop` for the dev branch, or a versioned tag like `20260401-143022-a1b2c3d` to pin a specific build. |

---

## URL Configuration

This group controls how the platform constructs public-facing URLs. **The values must match the URL your browser/client actually uses to reach the service.** Getting this wrong causes OAuth `redirect_uri_mismatch` errors.

| Variable | local | vm-ip | vm-domain |
|----------|-------|-------|-----------|
| `API_BASE` | `http://localhost/api` | `https://<ip>/api` | `https://api.yourdomain.com` |
| `FRONTEND_URL` | `http://localhost/app` | `https://<ip>/app` | `https://app.yourdomain.com` |
| `MCP_GATEWAY_URL` | `http://localhost/mcp` | `https://<ip>/mcp` | `https://mcp.yourdomain.com` |
| `VITE_API_BASE_URL` | `http://localhost/api` | `https://<ip>/api` | `https://api.yourdomain.com` |

> **`VITE_API_BASE_URL`** is injected at **container start** via `docker-entrypoint.sh` — no rebuild needed. Set it in `.env` and restart the frontend container. See [Frontend Runtime Variables](#frontend-runtime-variables-vite) below.

---

## Frontend Runtime Variables (Vite)

The frontend image is **environment-agnostic**. `VITE_APP_BASE_PATH` is the only value hardcoded at build time — everything else is injected at container startup. This means the same Docker image can be deployed to local, dev, and production environments by simply changing environment variables.

### How runtime injection works

`frontend/docker-entrypoint.sh` runs once when the container starts. It reads environment variables and writes them into `/usr/share/nginx/html/env.js`:

```js
window._env_ = {
  VITE_API_BASE_URL: "https://api.yourdomain.com",
  VITE_SENTRY_DSN: "https://...",
  ...
};
```

`index.html` loads `env.js` before the app bundle, so `window._env_` is populated before React initialises. The app module `frontend/src/runtime-env.js` reads `window._env_` first, falling back to `import.meta.env` only during `npm run dev` (where the Docker entrypoint never runs).

### Runtime-only variables (no rebuild needed)

Set these as container environment variables. Restart the frontend container to apply changes.

| Variable | Default | Purpose |
|----------|---------|---------|
| `VITE_API_BASE_URL` | `/api` | HTTP base for all SPA → backend calls. |
| `VITE_SENTRY_DSN` | _(empty)_ | Sentry browser DSN. |
| `VITE_SENTRY_ENVIRONMENT` | `production` | Sentry env tag for the browser SDK. |
| `VITE_SENTRY_TRACES_SAMPLE_RATE` | `0.1` | Browser transaction sample rate. |
| `VITE_SENTRY_PROFILES_SAMPLE_RATE` | `0.05` | Browser profiling sample rate. |
| `VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE` | `0.1` | Session replay rate (% of all sessions). |
| `VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE` | `1.0` | Session replay capture on error. |
| `VITE_POSTHOG_API_KEY` | _(empty)_ | PostHog project key for the browser SDK. |
| `VITE_POSTHOG_HOST` | `https://app.posthog.com` | PostHog ingest endpoint. |
| `VITE_POSTHOG_ENABLED` | `true` | Set `false` to disable analytics. |
| `VITE_APP_VERSION` | _(empty)_ | Release version string for Sentry `release` tag (e.g. `1.2.3`). |

### Build-time only (requires rebuild)

| Variable | Value | Why build-time |
|----------|-------|----------------|
| `VITE_APP_BASE_PATH` | `/app/` (hardcoded in `Dockerfile.prod`) | Vite `base` is embedded in the compiled asset paths and the HTML file — it cannot be changed at runtime. **Must match the `/app/` path prefix in the proxy nginx config.** Wrong value → MIME-type errors loading CSS/JS. |

#### Domain mode (Option A): serving the SPA at `/` instead of `/app/`

In **IP/path mode** (default), the proxy rewrites `/app/*` → `/*` before forwarding to the frontend container. `VITE_APP_BASE_PATH=/app/` is correct.

In **domain mode** (`DOMAIN_PLATFORM=app.yourdomain.com`), the proxy creates a dedicated virtual host and routes `/` directly — no prefix stripping. The SPA must be built with `VITE_APP_BASE_PATH=/`.

```bash
# Build a domain-mode frontend image (base path = /)
VITE_APP_BASE_PATH=/ docker compose build frontend

# Or with raw docker build:
docker build \
  -f frontend/Dockerfile.prod \
  --build-arg VITE_APP_BASE_PATH=/ \
  -t ghcr.io/cognitivtrust/frontend:domain \
  frontend/
```

All other `VITE_*` variables still require **no rebuild** — they are always passed at runtime regardless of deployment mode.

### Applying runtime changes

```bash
# Update .env with new values, then:
docker compose up -d --no-deps frontend   # restart to regenerate env.js
```

No rebuild, no CI pipeline — changes take effect in seconds.

---

## Website Build-Time Variables (Next.js)

Same rebuild rules as Vite — baked into the `website` image:

| Variable | Default | Purpose |
|----------|---------|---------|
| `NEXT_PUBLIC_API_URL` | `/api` | Backend base URL for any API calls made from the marketing site. |
| `NEXT_PUBLIC_PLATFORM_URL` | `/app` | Link target for "Open App" buttons on the marketing site. Must match `VITE_APP_BASE_PATH` above. |

---

## Database

| Variable | Default (local dev) | Description |
|----------|--------------------|-|
| `DB_HOST` | `postgres` | PostgreSQL hostname. In Docker Compose this is the service name. Leave empty in test environments. |
| `DB_PORT` | `5432` | PostgreSQL port. |
| `DB_NAME` | `cognitivtrust` | Database name. |
| `DB_USER` | `ct_user` | PostgreSQL username. |
| `DB_PASSWORD` | `ct_pass` | PostgreSQL password. Use a strong password in production. |
| `DATABASE_URL` | _(constructed from above)_ | Override the full SQLAlchemy connection string. Format: `postgresql+psycopg://user:pass@host:port/dbname` |

**CloudSQL (production):**

| Variable | Description |
|----------|-------------|
| `CLOUDSQL_INSTANCE` | Cloud SQL instance connection name (e.g. `project:region:instance`). Required when `COMPOSE_PROFILES=prod`. |

---

## Redis

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_URL` | `redis://redis:6379/0` | Redis connection URL. Uses the Docker service name in Compose. For local native run: `redis://localhost:6379/0`. |

---

## RabbitMQ / Celery Broker

| Variable | Default | Description |
|----------|---------|-------------|
| `RABBITMQ_URL` | `amqp://ct_user:ct_pass@rabbitmq:5672/` | AMQP broker URL. Uses the Docker service name in Compose. |
| `RABBITMQ_USER` | `ct_user` | RabbitMQ admin username (used by the management UI and broker). |
| `RABBITMQ_PASSWORD` | `ct_pass` | RabbitMQ admin password. |
| `WEB_CONCURRENCY` | `1` | Number of Uvicorn worker processes. Set to `2`–`4` for production load. |

---

## OAuth Providers

At least one OAuth provider must be configured for user login.

### Google

| Variable | Description |
|----------|-------------|
| `GOOGLE_CLIENT_ID` | Google OAuth 2.0 client ID. Obtain at [console.cloud.google.com](https://console.cloud.google.com). |
| `GOOGLE_CLIENT_SECRET` | Google OAuth 2.0 client secret. |

**Redirect URI to register**: `{API_BASE}/v1/auth/oauth/google/callback`

### GitHub — Platform Login (OAuth App)

Used **only** for user identity ("Login with GitHub"). Scopes: `read:user user:email`.

| Variable | Description |
|----------|-------------|
| `GH_CLIENT_ID` | GitHub OAuth App client ID. |
| `GH_CLIENT_SECRET` | GitHub OAuth App client secret. |

**Redirect URI to register**: `{API_BASE}/v1/auth/oauth/github/callback`

### GitHub — Org Integration (GitHub App)

Used for repository access, PR analysis, and webhook delivery. Required for the VCS integration feature. Not used for user login.

| Variable | Description |
|----------|-------------|
| `GH_APP_ID` | Numeric App ID shown in the GitHub App settings page. |
| `GH_APP_PRIVATE_KEY` | Base64-encoded PEM private key generated in GitHub App settings. Generate: `base64 -w 0 private-key.pem` |
| `GH_APP_WEBHOOK_SECRET` | HMAC secret matching the webhook secret configured in the GitHub App settings. Required — all webhook payloads without a valid signature are rejected. |
| `GH_APP_SLUG` | App slug from the App's public URL: `https://github.com/apps/{slug}` |

**Webhook endpoint**: `POST {API_BASE}/v1/plugins/github/webhooks`
**Setup callback**: `GET {API_BASE}/v1/plugins/github/app/setup`

### Azure DevOps

| Variable | Description |
|----------|-------------|
| `AZURE_DEVOPS_CLIENT_ID` | Azure DevOps OAuth App ID. |
| `AZURE_DEVOPS_CLIENT_SECRET` | Azure DevOps OAuth client secret. |

**Redirect URI to register**: `{API_BASE}/v1/auth/oauth/azure_devops/callback`

---

## Integrations

### Slack

| Variable | Description |
|----------|-------------|
| `SLACK_CLIENT_ID` | Slack App OAuth 2.0 client ID. |
| `SLACK_CLIENT_SECRET` | Slack App OAuth 2.0 client secret. |
| `SLACK_SIGNING_SECRET` | Slack App signing secret (for webhook verification). Found in **Basic Information** in the Slack app settings. |

**Redirect URI to register**: `{API_BASE}/v1/auth/oauth/slack/callback`

### Anthropic (AI Governance Engine)

| Variable | Description |
|----------|-------------|
| `ANTHROPIC_API_KEY` | Anthropic API key. Required for governance AI agent. Without it, `FULL_INTELLIGENCE` events fall back to blocklist-only and the governance engine logs a warning. |
| `ANTHROPIC_MODEL` | _(optional)_ Claude model to use. Defaults to `claude-3-5-sonnet-20241022`. |

### Atlassian Forge {#atlassian-forge}

Required when offering **Cloud Forge** mode (`DEPLOYMENT_MODE=cloud`). OAuth fields are only needed if you also expose **Cloud OAuth** mode.

| Variable | Required | Description |
|----------|----------|-------------|
| `FORGE_APP_ID` | Forge mode | App ARI from `forge register` (`ari:cloud:ecosystem::app/<uuid>`) |
| `FORGE_REMOTE_SIGNING_SECRET` | Forge mode | Shared secret for FIT verification; must match Developer Console → Settings → Remote |
| `FORGE_INSTALL_URL` | Forge mode | Direct install URL from Developer Console → Distribution |
| `ATLASSIAN_CLIENT_ID` | OAuth mode | Atlassian OAuth 2.0 integration client ID |
| `ATLASSIAN_CLIENT_SECRET` | OAuth mode | Atlassian OAuth 2.0 client secret |
| `ATLASSIAN_OAUTH_CALLBACK_URL` | OAuth mode | Defaults to `{API_BASE}/v1/auth/oauth/atlassian_forge/callback` |

Forge app source: `backend/plugins/platform/atlassian_forge/app/`. Setup: [Atlassian Setup Guide](../features/integrations/atlassian-forge/setup.md). Local templates: [integration_creds/README.md](../../integration_creds/README.md).

After `forge register`, set all three `FORGE_*` variables and mirror `FORGE_REMOTE_SIGNING_SECRET` in the Atlassian Developer Console → **Settings** → **Remote**, then restart the backend.

### Notion {#notion}

Required when `DEPLOYMENT_MODE=cloud` and Notion integration is enabled.

| Variable | Required when | Description |
|----------|--------------|-------------|
| `NOTION_CLIENT_ID` | `DEPLOYMENT_MODE=cloud` | Notion OAuth integration client ID. Obtain at [notion.so/my-integrations](https://www.notion.so/my-integrations). If empty, OAuth URL generation will silently produce an invalid URL. |
| `NOTION_CLIENT_SECRET` | `DEPLOYMENT_MODE=cloud` | Notion OAuth integration client secret. If empty, the token exchange step will fail with a 500. |

**Redirect URI to register**: `{API_BASE}/v1/auth/oauth/notion/callback`

---

## SSL / Domain (Proxy Container)

Only relevant for `local-proxy`, `vm-ip`, and `vm-domain` modes.

| Variable | Description |
|----------|-------------|
| `DOMAIN_API` | Public hostname for the API (e.g. `api.yourdomain.com`). Leave empty for IP mode (self-signed). |
| `DOMAIN_APP` | Public hostname for the frontend (e.g. `app.yourdomain.com`). |
| `DOMAIN_WEBSITE` | Public hostname for the marketing site (e.g. `yourdomain.com`). |
| `DOMAIN_MCP` | Public hostname for the MCP gateway (e.g. `mcp.yourdomain.com`). |
| `CERTBOT_EMAIL` | Email address for Let's Encrypt registration. Required when `DOMAIN_*` vars are set. |

When `DOMAIN_*` are unset, the proxy generates a **self-signed certificate** for `localhost` and stores it in `volumes/proxy/certs/`.

---

## JWT Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `JWT_EXPIRES_MIN` | `43200` | JWT token expiry in minutes. Default is 30 days. |
| `JWT_ALGORITHM` | `HS256` | JWT signing algorithm. |

---

## Deployment Mode

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DEPLOYMENT_MODE` | No | `cloud` | Set to `on_prem` for self-hosted deployments. Controls which connect flow is presented for GitHub, Slack, Linear, and Atlassian plugins. |

!!! warning "Settings are cached at startup"
    `get_settings()` uses `@lru_cache(maxsize=1)` — settings are read once when the backend process starts. After changing any environment variable (including `DEPLOYMENT_MODE`), you must restart the backend container:

    ```bash
    docker compose restart backend
    # or for a full rebuild:
    docker compose down && docker compose up -d
    ```

### Cloud vs On-Prem Environment Variables

When `DEPLOYMENT_MODE=cloud`:

- `GH_APP_ID`, `GH_APP_PRIVATE_KEY`, `GH_APP_WEBHOOK_SECRET`, `GH_APP_SLUG` are **required** for GitHub App integration
- `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SLACK_SIGNING_SECRET` are **required** for Slack OAuth
- `LINEAR_CLIENT_ID`, `LINEAR_CLIENT_SECRET` are **required** for Linear OAuth
- `ATLASSIAN_*` Forge credentials are **required** for Atlassian Forge

When `DEPLOYMENT_MODE=on_prem`:

- None of the above app credentials are required — customers configure their own credentials via the UI
- `ENCRYPTION_KEY` is **strongly recommended** (credentials stored in the database must be encrypted at rest)

See the per-integration on-prem setup guides:

- [GitHub — PAT setup](../features/integrations/github/on-prem-pat.md)
- [Slack — Manifest wizard](../features/integrations/slack/on-prem-manifest.md)
- [Linear — API key setup](../features/integrations/linear/on-prem-api-key.md)
- [Atlassian — Data Center PAT setup](../features/integrations/atlassian/on-prem-pat.md)

---

## Rate Limiting

| Variable | Default | Description |
|----------|---------|-------------|
| `RATE_LIMIT_ENABLED` | `true` | Set to `false` to disable rate limiting entirely. Useful for local dev/testing. |

---

## MCP Security Layer and SCA {#mcp-security-layer-sca}

These variables apply to the **backend** (`backend/`) and **MCP gateway** (`mcp-gateway/`). The FastAPI router for `/v1/mcp_security` is **only** mounted when `MCP_SECURITY_V1_ENABLED=true`. The gateway registers **`secure_diff_review`** and **`secure_graph_review`** when the master flag is on (each can be turned off with its sub-flag; empty or unset means **enabled** for those two). **`verify_dependencies`** is registered only when **`MCP_SECURITY_SCA_ENABLED=true`** on the gateway **and** the same flag is set on the backend for the HTTP route.

| Variable | Service(s) | When | Notes |
|----------|-------------|------|-------|
| `MCP_SECURITY_V1_ENABLED` | backend, mcp-gateway | ⚡ Runtime | Master switch for `/v1/mcp_security` and MCP security tools. |
| `MCP_SECURITY_SCA_ENABLED` | backend, mcp-gateway | ⚡ Runtime | Exactly `true` enables **`verify_dependencies`** (MCP tool + HTTP). Unset or false keeps it disabled. |
| `MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED` | mcp-gateway | ⚡ Runtime | When `false`, `secure_diff_review` is not exposed via MCP. |
| `MCP_SECURITY_SECURE_GRAPH_REVIEW_ENABLED` | mcp-gateway | ⚡ Runtime | When `false`, `secure_graph_review` is not exposed via MCP. |
| `POLICY_INTELLIGENCE_MODEL_SECURE_*` | backend | ⚡ Runtime | Models for intent, plan check, diff candidates, graph verifier (see [MCP Security overview](../features/mcp-security/overview.md)). |

SCA behavior, request limits, and response fields: [SCA — Dependency verification](../features/sca/overview.md).

### SCA AI Intelligence

| Var | Default | Purpose |
|---|---|---|
| `MCP_SECURITY_SCA_AI_EXPLAIN_ENABLED` | `false` | Layer A on/off |
| `MCP_SECURITY_SCA_AI_REMEDIATE_ENABLED` | `false` | Layer B on/off |
| `MCP_SECURITY_SCA_AI_PR_COMMENT_ENABLED` | `false` | Layer C on/off |
| `MCP_SECURITY_SCA_AI_SEMANTIC_REACHABILITY_ENABLED` | `false` | Layer D on/off |
| `MCP_SECURITY_SCA_AI_COPILOT_ENABLED` | `false` | Layer E on/off |
| `MCP_SECURITY_SCA_AI_KILL_SWITCH` | `false` | Master kill |
| `SCA_AI_SDK_MODEL` | `claude-haiku-4-5` | Default model |
| `SCA_AI_SDK_OVERLOAD_MAX_ATTEMPTS` | `3` | SDK retry attempts |
| `SCA_AI_SDK_OVERLOAD_BASE_DELAY_SECONDS` | `2.0` | SDK retry base delay |
| `SCA_AI_DAILY_TOKEN_BUDGET_PER_ORG` | `200000` | Cost cap |
| `SCA_AI_HALLUCINATION_REDACTION_THRESHOLD` | `0.30` | Drop threshold |

### SCA extended analysis (deterministic)

Backend feature flags and sizing knobs for optional **deterministic** SCA modules:
transitive lockfile analysis, EPSS / CISA KEV exploitability enrichment on
advisory references, and static reachability hints from source files. All
feature flags default to `false`. These modules are **strictly additive** with
respect to core OSV/registry verdicts — they must not change `verdict`, severity,
or blocked vs warn classification based solely on exploitability or reachability
labels.

| Var | Default | Purpose |
|---|---|---|
| `MCP_SECURITY_SCA_TRANSITIVE_ENABLED` | `false` | Enable transitive lockfile analysis (npm/poetry/pipfile/requirements). |
| `MCP_SECURITY_SCA_EXPLOITABILITY_ENABLED` | `false` | Enable EPSS + CISA KEV enrichment of advisory references. |
| `MCP_SECURITY_SCA_REACHABILITY_ENABLED` | `false` | Enable static reachability hints (no LLM). |
| `SCA_TRANSITIVE_MAX_NODES` | `5000` | Hard cap on dependency-graph nodes. |
| `SCA_TRANSITIVE_MAX_EDGES` | `20000` | Hard cap on dependency-graph edges. |
| `SCA_REACHABILITY_MAX_FILES` | `500` | Max repository files scanned per request. |
| `SCA_REACHABILITY_MAX_FILE_BYTES` | `200000` | Per-file size cap; oversized files are skipped. |
| `SCA_REACHABILITY_MAX_TOTAL_BYTES` | `5000000` | Aggregate byte cap across scanned files. |
| `SCA_EPSS_TIMEOUT_MS` | `1500` | FIRST EPSS HTTP timeout (milliseconds). |
| `SCA_EPSS_CACHE_TTL_SECONDS` | `86400` | Redis cache TTL for per-CVE EPSS lookups. |
| `SCA_KEV_CACHE_TTL_SECONDS` | `86400` | Redis cache TTL for per-CVE KEV entries. |

---

## CORS Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `EXTRA_CORS_ORIGINS` | _(empty)_ | Comma-separated list of additional allowed browser origins. Use this to add a dynamic ngrok / tunnel URL without changing `FRONTEND_URL`. Example: `https://abc123.ngrok.io,http://localhost:5173` |
| `FRONTEND_URL` | `http://localhost:8080` | Already added to the CORS allowlist automatically. |
| `WEBSITE_URL` | `http://localhost:3000` | Already added to the CORS allowlist automatically. |
| `DEBUG` | `false` | When `true`, automatically adds `http://localhost`, `http://localhost:8080`, `http://localhost:5173`, `http://localhost:3000`, `http://localhost:7001` to the CORS allowlist. |

> For the ngrok + OAuth redirect setup, see [Local Tunneling (ngrok)](#local-tunneling-ngrok--oauth--cors-setup) at the top of this page.

---

## Plugin Dev & Testing Variables

These variables are read directly by individual plugin implementations, not by the central `Settings` dataclass. They let you test plugin webhook delivery and messaging **without completing the full OAuth flow** — useful during local development and CI.

---

### All VCS Plugins (GitHub + Azure DevOps) — Webhook URL Override

Both VCS plugins use the same fallback chain to build the public webhook URL they register with the provider when a user connects their account:

```
DEV_WEBHOOK_URL  →  API_BASE_URL  →  API_BASE  →  http://localhost/api
```

| Variable | Default | Purpose |
|----------|---------|---------|
| `DEV_WEBHOOK_URL` | _(empty)_ | **Dev-only.** Set this to your ngrok / tunnel URL to receive webhooks locally (e.g. `https://abc123.ngrok.io`). Takes priority over `API_BASE`. |
| `API_BASE_URL` | _(empty)_ | Alias for `API_BASE`. Used by the settings object as `BACKEND_URL`. |
| `API_BASE` | `http://localhost/api` | Primary URL config. Used when `DEV_WEBHOOK_URL` is not set. In production this is always set correctly — `DEV_WEBHOOK_URL` is only needed locally. |

> **Why not just use `API_BASE`?** `API_BASE` is baked into OAuth redirect URIs and must match what's registered with the provider. `DEV_WEBHOOK_URL` lets you point webhooks at a different public URL (ngrok) without breaking OAuth callbacks.

---

### GitHub Plugin

The GitHub plugin uses a **GitHub App** for integration (not an OAuth App). The OAuth App vars
(`GH_CLIENT_ID` / `GH_CLIENT_SECRET`) are only for platform user *login*.

| Variable | Default | Description |
|----------|---------|-------------|
| `GH_CLIENT_ID` | `""` | GitHub OAuth App client ID — **login only** (`read:user user:email` scopes). |
| `GH_CLIENT_SECRET` | `""` | GitHub OAuth App client secret — **login only**. |
| `GH_APP_ID` | `""` | GitHub App numeric ID — required for org integration. |
| `GH_APP_PRIVATE_KEY` | `""` | Base64-encoded PEM private key for the GitHub App. |
| `GH_APP_WEBHOOK_SECRET` | `""` | HMAC secret shared with GitHub App for webhook signature verification. Required. |
| `GH_APP_SLUG` | `""` | App slug used to construct the install URL. |

**Testing GitHub App webhooks locally:**

```bash
# 1. Start a tunnel — GitHub App webhooks need a public HTTPS URL
ngrok http 80

# 2. Set the GitHub App webhook URL in your GitHub App settings to:
#    https://abc123.ngrok.io/v1/plugins/github/webhooks

# 3. In .env — GitHub App configuration
GH_APP_ID=123456
GH_APP_PRIVATE_KEY=<base64-encoded PEM>
GH_APP_WEBHOOK_SECRET=my_local_test_secret
GH_APP_SLUG=my-app-slug

# 4. Restart the backend
docker compose restart backend

# 5. Install the App on a GitHub org — the platform will receive the
#    installation.created webhook automatically via the ngrok tunnel
```

---

### Azure DevOps Plugin

| Variable | Aliases | Default | Description |
|----------|---------|---------|-------------|
| `AZURE_DEVOPS_CLIENT_ID` | `ADO_CLIENT_ID`, `AZDO_CLIENT_ID` | `""` | Azure DevOps OAuth App ID. All three aliases are equivalent. |
| `AZURE_DEVOPS_CLIENT_SECRET` | `ADO_CLIENT_SECRET`, `AZDO_CLIENT_SECRET` | `""` | Azure DevOps OAuth client secret. |
| `AZURE_DEVOPS_TENANT_ID` | — | `organizations` | Azure tenant scope. Use `organizations` for multi-tenant apps, or a specific tenant GUID to restrict to one AAD directory. |
| `AZURE_DEVOPS_REDIRECT_URI` | `AZURE_REDIRECT_URI` | Constructed from `API_BASE` | Override the OAuth redirect URI. Set when the auto-constructed URL doesn't match what you registered in Azure. |
| `ADO_WEBHOOK_SECRET` | — | Auto-generated per org: `ct_ado_wh_<org_id>` | HMAC secret for verifying Azure DevOps service hook payloads. Set explicitly for a predictable testing secret. |

**Testing webhooks locally:**

```bash
# In .env
DEV_WEBHOOK_URL=https://abc123.ngrok.io
ADO_WEBHOOK_SECRET=my_ado_test_secret
AZURE_DEVOPS_TENANT_ID=organizations
```

After connecting the integration, the plugin auto-registers the service hook in Azure DevOps pointing at the ngrok URL.

---

### Slack Plugin

The Slack plugin has a **dev mode** that bypasses the full OAuth + database token lookup. This lets you send real Slack messages and receive webhooks during development without going through the install flow.

| Variable | Default | Description |
|----------|---------|-------------|
| `SLACK_CLIENT_ID` | `""` | Slack App OAuth 2.0 client ID. Required for the production install flow. |
| `SLACK_CLIENT_SECRET` | `""` | Slack App OAuth 2.0 client secret. |
| `SLACK_SIGNING_SECRET` | `""` | Slack App signing secret. Used to verify HMAC-SHA256 signatures on every incoming webhook. If not set, all webhooks are rejected. Found under **Basic Information** in your Slack app settings. |
| `SLACK_BOT_SCOPES` | See plugin source | Comma-separated list of OAuth scopes to request. Defaults to the minimum required set. Override to add custom scopes. |

**Dev mode variables (local testing only — do not set in production):**

| Variable | Default | Description |
|----------|---------|-------------|
| `SLACK_DEV_MODE` | `false` | Set to `true` (or `1`, `yes`) to activate dev mode. Enables `SLACK_BOT_TOKEN` and `SLACK_DEV_*` fallbacks. |
| `SLACK_BOT_TOKEN` | _(empty)_ | A static bot token (`xoxb-...`). In dev mode, the plugin uses this token directly instead of looking up a stored token from the database. Obtain from **OAuth & Permissions → Bot User OAuth Token** in your Slack app. |
| `SLACK_DEV_ORG_ID` | _(empty)_ | Integer org ID to use when the webhook payload has no `team_id` or the `team_id` is not matched in the database. Lets you route dev webhooks to your local org. |
| `SLACK_DEV_CHANNEL` | _(empty)_ | Channel name or ID (e.g. `#general` or `C01234567`) to use as the notification channel when no channel is configured in the database. |

**Example dev mode `.env`:**

```bash
# Enable Slack dev mode
SLACK_DEV_MODE=true
SLACK_BOT_TOKEN=xoxb-0000000000-0000000000000-xxxxxxxxxxxxxxxxxxxx
SLACK_DEV_ORG_ID=1
SLACK_DEV_CHANNEL=#ct-dev-alerts
SLACK_SIGNING_SECRET=your_signing_secret_from_slack_app

# Full OAuth (not needed in pure dev mode, but needed for testing the install flow)
SLACK_CLIENT_ID=
SLACK_CLIENT_SECRET=
```

**Receiving Slack webhooks locally:**

```bash
# Start a tunnel to the nginx proxy
ngrok http 80

# In your Slack app → Event Subscriptions → Request URL:
# https://<ngrok-url>/v1/plugins/slack/webhooks?org_id=<SLACK_DEV_ORG_ID>
```

> **Important:** `SLACK_DEV_MODE` is documented as temporary in the plugin source. It exists to allow local message and webhook testing before the OAuth install flow is production-validated. Remove these vars from `.env` in any staging or production environment.

---

### Jira Plugin

The Jira plugin is **credential-DB-only** — there are no plugin-specific env vars. All credentials (OAuth access token, site URL, project key) are stored in the database after the user connects via the UI.

To test Jira locally, complete the OAuth connect flow in the UI at `Settings → Integrations → Jira`. The plugin config requires:
- `site_url`: Your Atlassian site URL (e.g. `https://myorg.atlassian.net`)
- `project_key`: Default project for ticket creation (e.g. `SEC`)

---

### IDE Plugins (Cursor, Claude Code)

Both IDE plugins use `CredentialType.API_KEY` stored in the database. No plugin-specific env vars are read. Configuration is done entirely through the UI at `Settings → Integrations`.

The backend-level env var that matters for IDE plugins is the **Anthropic API key** used by the governance AI agent (not the IDE plugin itself):

| Variable | Description |
|----------|-------------|
| `ANTHROPIC_API_KEY` | Required for the AI governance engine to evaluate IDE hook events. IDE plugin connections do not require this — governance evaluation does. |

---

## Observability / Debug

| Variable | Default | Description |
|----------|---------|-------------|
| `DEBUG` | `false` | Enables debug routes (e.g. test token generation). **Never set in production.** |
| `LOG_LEVEL` | `INFO` | Log verbosity: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |
| `LOG_FORMAT` | `json` | Log output format: `json` (structured) or `text` (human-readable). Use `text` locally. |
| `APP_VERSION` | `dev` | Release version string appended to Sentry `release` tag (e.g. `1.2.3`). |
| `ENVIRONMENT` | `production` | Deployment environment label injected into OTEL span resource attributes. |

### Sentry

| Variable | Default | Description |
|----------|---------|-------------|
| `SENTRY_DSN` | _(empty)_ | Sentry DSN for error tracking. Optional. |
| `SENTRY_ENVIRONMENT` | `production` | Sentry environment tag (`development`, `staging`, `production`). |
| `SENTRY_TRACES_SAMPLE_RATE` | `0.1` | Fraction of transactions to send to Sentry (0.0–1.0). |
| `SENTRY_PROFILES_SAMPLE_RATE` | `0.05` | Fraction of transactions to profile. Set `1.0` in dev, `0.0` to disable. |
| `VITE_SENTRY_DSN` | _(empty)_ | Frontend Sentry DSN. |
| `VITE_SENTRY_ENVIRONMENT` | `production` | Frontend Sentry environment tag. |
| `VITE_SENTRY_TRACES_SAMPLE_RATE` | `0.1` | Frontend tracing sample rate. |
| `VITE_SENTRY_PROFILES_SAMPLE_RATE` | `0.05` | Frontend profiling sample rate. |
| `VITE_SENTRY_REPLAYS_SESSION_SAMPLE_RATE` | `0.1` | Session replay sample rate (10% of all sessions). |
| `VITE_SENTRY_REPLAYS_ON_ERROR_SAMPLE_RATE` | `1.0` | Session replay capture on error (100%). |

### PostHog

| Variable | Default | Description |
|----------|---------|-------------|
| `POSTHOG_ENABLED` | `true` | Set to `false` to disable PostHog product analytics. |
| `POSTHOG_API_KEY` | _(empty)_ | PostHog project API key. Leave empty to disable even if `POSTHOG_ENABLED=true`. |
| `POSTHOG_HOST` | `https://app.posthog.com` | PostHog ingest endpoint. Change for self-hosted PostHog. |

### OpenTelemetry / Tracing

| Variable | Default | Description |
|----------|---------|-------------|
| `OBSERVABILITY_BACKEND` | `logfire` | Active tracing backend. `logfire` → Logfire cloud (requires `LOGFIRE_TOKEN`). `otel` → see `OTEL_EXPORTER_OTLP_ENDPOINT` below. |
| `LOGFIRE_TOKEN` | _(empty)_ | Pydantic Logfire write token. Required when `OBSERVABILITY_BACKEND=logfire`. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | _(empty)_ | Optional OTLP endpoint for `otel` mode. Empty → `ConsoleSpanExporter` (stdout, no extra service). Set to e.g. `http://otel-collector:4317` when running `docker-compose.otel.yml`. |
| `OTEL_TRACES_SAMPLER` | `parentbased_traceidratio` | OTEL sampler strategy for generic HTTP spans. |
| `OTEL_TRACES_SAMPLER_ARG` | `0.1` | Sampling ratio for `traceidratio` sampler (10% by default). |

### AI Observability

| Variable | Default | Description |
|----------|---------|-------------|
| `AI_CAPTURE_CONTENT` | `false` | Set `true` in dev/staging to capture full prompt/response text in spans. **Never enable in production with customer data.** |

### Daily Digest Reporting

| Variable | Default | Description |
|----------|---------|-------------|
| `SENTRY_API_TOKEN` | _(empty)_ | Read-only Sentry org-scoped token (`event:read`, `project:read`) for daily digest queries. |
| `SENTRY_ORG_SLUG` | _(empty)_ | Sentry organisation slug (e.g. `cognitivtrust`). |
| `SENTRY_PROJECT_SLUGS` | `backend,frontend` | Comma-separated list of Sentry project slugs to query. |
| `POSTHOG_PROJECT_ID` | _(empty)_ | PostHog numeric project ID for HogQL query API. |
| `POSTHOG_PERSONAL_API_KEY` | _(empty)_ | PostHog personal API key with Query-Read permission. |
| `DAILY_DIGEST_RECIPIENTS` | _(SMTP_FROM)_ | Comma-separated email recipients for the daily digest. |
| `DAILY_DIGEST_TZ` | `UTC` | Timezone for the 08:00 daily digest schedule (IANA tz string, e.g. `America/New_York`). |
| `REPORTS_BUCKET` | _(empty)_ | S3 bucket name for persisting rendered reports. Falls back to `volumes/reports/` when empty. |

---

## Complete `.env` Templates by Mode

### Mode 1: Local (nginx proxy — default)

```bash
# Compose
COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml

# URLs — all services accessed via nginx proxy, no ports
API_BASE=http://localhost/api
FRONTEND_URL=http://localhost:8080
MCP_GATEWAY_URL=http://localhost/mcp
VITE_API_BASE_URL=http://localhost/api

# Secrets (generate with: python -c "import secrets; print(secrets.token_hex(32))")
JWT_SECRET=<32-byte-hex>
ENCRYPTION_KEY=<32-byte-hex>
SESSION_SECRET=<32-byte-hex>

# Database (local Docker)
DB_HOST=postgres
DB_PORT=5432
DB_NAME=cognitivtrust
DB_USER=ct_user
DB_PASSWORD=ct_pass

# Redis & RabbitMQ
REDIS_URL=redis://redis:6379/0
RABBITMQ_URL=amqp://ct_user:ct_pass@rabbitmq:5672/
RABBITMQ_USER=ct_user
RABBITMQ_PASSWORD=ct_pass

# OAuth — at least one
GH_CLIENT_ID=
GH_CLIENT_SECRET=

# AI governance
ANTHROPIC_API_KEY=
```

---

### Mode 2: Local Proxy (full stack with nginx + self-signed cert)

```bash
# Compose — add proxy to the stack
COMPOSE_FILE=docker-compose.yml:docker-compose.dev.yml

# URLs — all traffic through the proxy at https://localhost
API_BASE=https://localhost/api
FRONTEND_URL=https://localhost/app
MCP_GATEWAY_URL=https://localhost/mcp
VITE_API_BASE_URL=https://localhost/api

# No DOMAIN_* vars → proxy generates self-signed cert
# DOMAIN_API=         (leave empty)

# Secrets
JWT_SECRET=<32-byte-hex>
ENCRYPTION_KEY=<32-byte-hex>
SESSION_SECRET=<32-byte-hex>

# Database, Redis, RabbitMQ — same as Mode 1
DB_HOST=postgres
...

# OAuth — redirect URIs must be https://localhost/api/v1/auth/oauth/*/callback
GH_CLIENT_ID=
GH_CLIENT_SECRET=

ANTHROPIC_API_KEY=
```

---

### Mode 3: VM with IP + Self-Signed Cert

```bash
COMPOSE_FILE=docker-compose.yml

# Replace <ip> with your VM's public IP
API_BASE=https://<ip>/api
FRONTEND_URL=https://<ip>/app
MCP_GATEWAY_URL=https://<ip>/mcp
VITE_API_BASE_URL=https://<ip>/api

# No DOMAIN_* → self-signed cert for <ip>

JWT_SECRET=<32-byte-hex>
ENCRYPTION_KEY=<32-byte-hex>
SESSION_SECRET=<32-byte-hex>

DB_HOST=postgres
DB_USER=ct_user
DB_PASSWORD=<strong-password>
DB_NAME=cognitivtrust

REDIS_URL=redis://redis:6379/0
RABBITMQ_URL=amqp://ct_user:<strong-password>@rabbitmq:5672/

IMAGE_REGISTRY=ghcr.io/cognitivtrust
IMAGE_TAG=latest
```

---

### Mode 4: VM with Domain + Let's Encrypt

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.prod.yml
COMPOSE_PROFILES=prod

DOMAIN_API=api.yourdomain.com
DOMAIN_APP=app.yourdomain.com
DOMAIN_WEBSITE=yourdomain.com
DOMAIN_MCP=mcp.yourdomain.com
CERTBOT_EMAIL=admin@yourdomain.com

API_BASE=https://api.yourdomain.com
FRONTEND_URL=https://app.yourdomain.com
MCP_GATEWAY_URL=https://mcp.yourdomain.com
VITE_API_BASE_URL=https://api.yourdomain.com

JWT_SECRET=<32-byte-hex>
ENCRYPTION_KEY=<32-byte-hex>
SESSION_SECRET=<32-byte-hex>

DB_HOST=localhost         # cloudsql-proxy exposes on localhost:5432
DB_USER=ct_user
DB_PASSWORD=<strong-password>
DB_NAME=cognitivtrust
CLOUDSQL_INSTANCE=project:region:instance

REDIS_URL=redis://redis:6379/0
RABBITMQ_URL=amqp://ct_user:<strong-password>@rabbitmq:5672/

IMAGE_REGISTRY=ghcr.io/cognitivtrust
IMAGE_TAG=latest

GH_CLIENT_ID=
GH_CLIENT_SECRET=
ANTHROPIC_API_KEY=
```

---

---

## Syncing to GitHub Actions Environments

Use `scripts/gh-env-sync.sh` to push any `.env.*` file to a GitHub Actions environment. Sensitive variables are automatically stored as **secrets** (encrypted, masked in logs); the rest become plain **variables**. Only values that differ from the remote are updated; a diff table is printed and you confirm before apply (`--yes` to skip prompt; `--dry-run` for preview only).

```bash
# Sync local env — uses scripts/gh-secrets-list.txt automatically
./scripts/gh-env-sync.sh .env.local LOCAL-DEV

# Dry-run: diff table only, no confirmation or writes
./scripts/gh-env-sync.sh .env.prod PRODUCTION --dry-run

# Override which names are treated as secrets
./scripts/gh-env-sync.sh .env.prod PRODUCTION \
    --secrets JWT_SECRET,DB_PASSWORD,ANTHROPIC_API_KEY

# Target a specific repo
./scripts/gh-env-sync.sh .env.prod PRODUCTION \
    --repo CognitivTrust/platform
```

### Variable vs. secret classification

The default secrets list lives in `scripts/gh-secrets-list.txt`. Variables listed there are pushed with `gh secret set`; everything else uses `gh variable set`.

Pre-classified secrets include: `JWT_SECRET`, `ENCRYPTION_KEY`, `SESSION_SECRET`, `DB_PASSWORD`, `GH_APP_PRIVATE_KEY`, `GH_APP_WEBHOOK_SECRET`, `ANTHROPIC_API_KEY`, `SLACK_CLIENT_SECRET`, `SLACK_SIGNING_SECRET`, `SMTP_PASS`, and all OAuth client secrets.

### Why `GH_APP_*` instead of `GITHUB_APP_*`

GitHub Actions reserves the `GITHUB_` prefix for its own context variables. Any variable or secret name starting with `GITHUB_` is rejected by the API (HTTP 422). The platform uses `GH_APP_ID`, `GH_APP_PRIVATE_KEY`, `GH_APP_WEBHOOK_SECRET`, and `GH_APP_SLUG` to avoid this conflict. The sync script also skips any `GITHUB_*` names with a warning.

See [CI/CD Setup — Syncing env files](../operations/cicd.md#syncing-env-files-to-github-environments) for the full reference.

---

## PRS (Production Readiness Score)

PRS spans **brain-api**, the **platform read proxy**, and the **frontend** runtime config. Full semantics: [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md).

### Brain API flags (also in `.env.brain`)

| Variable | Service | When | Default (`.env.example`) | Notes |
|----------|---------|------|--------------------------|-------|
| `PRS_V2_ENABLED` | brain-api | ⚡ Runtime | `true` | Master switch for `/v2` routes; disable only with explicit `false` |
| `PRS_V1_SUNSET_AT` | brain-api | ⚡ Runtime | empty | ISO datetime; v1 `Sunset` header |
| `PRS_PROJECT_ROLLUP_ENABLED` | brain-api | ⚡ Runtime | `true` | Project readiness endpoints; disable only with explicit `false` |
| `PRS_PROJECTION_ENABLED` | brain-api | ⚡ Runtime | `true` | If-merged projection; disable only with explicit `false` |
| `PRS_GATE_RECOMMENDATION_ENABLED` | brain-api | ⚡ Runtime | `true` | Merge recommendation on surfaces; disable only with explicit `false` |
| `PRS_LLM_EXPLAIN_ENABLED` | brain-api | ⚡ Runtime | `false` | Requires `PRS_LLM_PROVIDER` + `PRS_LLM_MODEL` |
| `PRS_LLM_PROVIDER` | brain-api | ⚡ Runtime | empty | e.g. `openai` |
| `PRS_LLM_MODEL` | brain-api | ⚡ Runtime | empty | Model id |
| `PRS_LLM_MAX_TOKENS` | brain-api | ⚡ Runtime | `800` | Explainer token budget |
| `PRS_LLM_TIMEOUT_MS` | brain-api | ⚡ Runtime | `15000` | Explainer timeout |
| `PRS_LLM_RETRY_BUDGET` | brain-api | ⚡ Runtime | `1` | Retries before deterministic fallback |
| `PRS_BROKER_ENABLED` | brain-api | ⚡ Runtime | `true` | `POST /v2/prs/presentation`; disable only with explicit `false` |
| `PRS_SURFACE_UI_ENABLED` | brain-api | ⚡ Runtime | `true` | UI adapter; disable only with explicit `false` |
| `PRS_SURFACE_PR_COMMENT_ENABLED` | brain-api | ⚡ Runtime | `true` | PR comment surface; disable only with explicit `false` |
| `PRS_SURFACE_SLACK_ENABLED` | brain-api | ⚡ Runtime | `true` | Slack surface; disable only with explicit `false` |
| `PRS_SURFACE_CI_ENABLED` | brain-api | ⚡ Runtime | `true` | CI surface; disable only with explicit `false` |
| `PRS_SURFACE_MCP_ENABLED` | brain-api | ⚡ Runtime | `true` | MCP surface; disable only with explicit `false` |
| `PRS_SIGNAL_SINK_ENABLED` | brain-api | ⚡ Runtime | `true` | Usage-event sink; disable only with explicit `false` |
| `PRS_SIGNAL_PROJECTOR_ENABLED` | brain-api | ⚡ Runtime | `true` | v3-oriented; disable only with explicit `false` |
| `PRS_OUTCOME_JOINER_ENABLED` | brain-api | ⚡ Runtime | `true` | v3-oriented; disable only with explicit `false` |
| `PRS_OUTCOME_JOIN_INTERVAL_S` | brain-api | ⚡ Runtime | `300` | Outcome joiner interval |
| `PRS_ACTIVE_LEARNING_ENABLED` | brain-api | ⚡ Runtime | `true` | Active learning; disable only with explicit `false` |
| `PRS_WEIGHTS_CALIBRATION_ENABLED` | brain-api | ⚡ Runtime | `true` | Weights calibration; disable only with explicit `false` |
| `PRS_WEIGHTS_PROMOTION_ENABLED` | brain-api | ⚡ Runtime | `true` | Weights promotion; disable only with explicit `false` |
| `BRAIN_INTERNAL_DB_DSN` | brain-api | ⚡ Runtime | empty | Optional signal DB |
| `BRAIN_READINESS_CACHE_TTL_S` | brain-api, linkers | ⚡ Runtime | `600` | Redis readiness cache |
| `BRAIN_READINESS_RECOMPUTE_DEBOUNCE_S` | brain-api, linkers | ⚡ Runtime | `30` | Debounce recomputes |
| `BRAIN_READINESS_PREVIEW_BUDGET_MS` | brain-api | ⚡ Runtime | `800` | Preview path budget |
| `BRAIN_READINESS_EXPLAIN_BUDGET_MS` | brain-api | ⚡ Runtime | `2000` | Explain path budget |

!!! note "brain-api code defaults"
    PRS flags are default-on across brain-api, the platform backend, the frontend runtime, and the MCP gateway. Leave PRS flags unset to keep them enabled; set a flag explicitly to `false` to disable that capability.

### Platform read proxy (root `.env` → backend)

| Variable | Service | When | Notes |
|----------|---------|------|-------|
| `BRAIN_API_URL` | backend | ⚡ Runtime | Upstream brain-api base URL (default `http://brain-api:8080`) |
| `BRAIN_API_TIMEOUT_SECONDS` | backend | ⚡ Runtime | Proxy timeout (default `30`) |
| `BRAIN_API_VERIFY_TLS` | backend | ⚡ Runtime | TLS verify for upstream |
| `BRAIN_API_REQUIRE_HTTPS_IN_PROD` | backend | ⚡ Runtime | Fail closed on http in prod |
| `BRAIN_API_USER_JWT_SECRET` | backend | ⚡ Runtime | Signs proxy JWT; defaults to `BRAIN_JWT_SECRET` |
| `BRAIN_API_USER_JWT_ALGORITHM` | backend | ⚡ Runtime | Default `HS256` |
| `BRAIN_API_USER_JWT_AUDIENCE` | backend | ⚡ Runtime | Default `cognitivtrust-platform` |
| `BRAIN_API_USER_JWT_ISSUER` | backend | ⚡ Runtime | Default `cognitivtrust-platform` |
| `BRAIN_API_USER_JWT_TTL_SECONDS` | backend | ⚡ Runtime | Default `300` |

### Platform PRS surfaces (backend / celery)

| Variable | Service | When | `.env.example` | Notes |
|----------|---------|------|----------------|-------|
| `PRS_PLATFORM_ENABLED` | backend, celery | ⚡ Runtime | `true` | Master switch for platform-owned PRS routes/tasks; disable only with explicit `false` |
| `PRS_PLATFORM_UI_ENABLED` | backend | ⚡ Runtime | `true` | Enables `/v1/prs/projects/*` and `/v1/prs/presentation`; disable only with explicit `false` |
| `PRS_PLATFORM_TASKS_ENABLED` | celery | ⚡ Runtime | `true` | Enables PRS background dispatch from PR/baseline flows; disable only with explicit `false` |
| `PRS_PLATFORM_PR_COMMENT_ENABLED` | backend, celery | ⚡ Runtime | `true` | Enables reviewer-facing PRS PR comments; disable only with explicit `false` |
| `PRS_PLATFORM_MCP_ENABLED` | backend, celery, mcp-gateway | ⚡ Runtime | `true` | Enables the MCP-facing readiness contract and `prs_readiness` tool; disable only with explicit `false` |
| `PRS_PLATFORM_CI_ENABLED` | backend | ⚡ Runtime | `true` | Enables the CI gate contract at `/v1/prs/ci/gate`; disable only with explicit `false` |
| `PRS_PLATFORM_BASELINE_SYNC_ENABLED` | celery | ⚡ Runtime | `true` | After a baseline finishes, refresh PRS comment fan-out for recent PRs; disable only with explicit `false` |
| `PRS_PLATFORM_CI_SCORE_THRESHOLD` | backend | ⚡ Runtime | `70` | Default minimum score when callers omit `score_threshold` |
| `PRS_PLATFORM_CI_FAIL_ON_NOT_READY` | backend | ⚡ Runtime | `true` | Fail closed when Brain returns deterministic `NOT_READY` |
| `PRS_PLATFORM_TIMEOUT_SECONDS` | backend | ⚡ Runtime | `10` | Upstream Brain request timeout for platform PRS surfaces |
| `PRS_PLATFORM_COMMENT_RETRY_LIMIT` | celery | ⚡ Runtime | `3` | Bounded retry budget for PRS PR comment delivery |
| `PRS_PLATFORM_SERVICE_SUBJECT` | backend | ⚡ Runtime | `service:prs` | `sub` claim used for service-to-Brain JWTs |

### Frontend (runtime `env.js`)

| Variable | Service | When | `.env.example` | Docker entrypoint default |
|----------|---------|------|----------------|---------------------------|
| `VITE_PRS_V2_ENABLED` | frontend | ⚡ Runtime | `true` | Enabled unless explicitly `false` |
| `VITE_PRS_PROJECT_TAB_ENABLED` | frontend | ⚡ Runtime | `true` | Enabled unless explicitly `false` |
| `VITE_API_BASE_URL` | frontend | ⚡ Runtime | empty | empty → same-origin `/api` |
| `VITE_BRAIN_ENABLED` | frontend | ⚡ Runtime | — | `true` |
| `VITE_BRAIN_CHANGE_VIEW` | frontend | ⚡ Runtime | — | `true` |

### Brain bridge feature flags (backend / celery)

| Variable | Service | When | Notes |
|----------|---------|------|-------|
| `BRAIN_ENABLED` | backend | ⚡ Runtime | Master Brain bridge switch |
| `BRAIN_PR_ANALYSIS` | backend | ⚡ Runtime | PR analysis → Brain facts (default `true` when bridge on) |
| `BRAIN_CHANGE_VIEW` | backend | ⚡ Runtime | Change view integration |
| `BRAIN_GOVERNANCE` | backend | ⚡ Runtime | Governance bridge |
| `BRAIN_COMPLIANCE` | backend | ⚡ Runtime | Compliance features |
| `BRAIN_PROVENANCE` | backend | ⚡ Runtime | Provenance extractors |

Ingest JWT alignment: use the same value for `BRAIN_INGEST_JWT_HS256_SECRET` and `BRAIN_INGEST_JWT_HS256_SECRET_CURRENT` — [ingest JWT mismatch](../bugs/brain-ingest-jwt-secret-mismatch.md).

---

## See Also

- [Quick Start — local setup](quick-start.md)
- [Deployment Guide — production setup](../operations/deployment.md)
- [SSL Setup — cert modes explained](../operations/ssl-setup.md)
- [Platform Ports Reference](../platform/ports-reference.md)
- [CI/CD Setup — env sync](../operations/cicd.md#syncing-env-files-to-github-environments)
- [PRS v2 Rollout](../features/governance/prs-v2-rollout.md)
