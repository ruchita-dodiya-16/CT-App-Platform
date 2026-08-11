# CognitivTrust Platform — Deployment Guide

## Architecture

```
Internet ──► :80/:443 ──► proxy container (nginx + certbot)
                              │
                    Docker internal network (appnet)
                              │
              ┌───────────────┼────────────────┬──────────────┐
              ▼               ▼                ▼              ▼
          website         frontend          backend       mcp-gateway
          :3000           :80               :8000         :7001
        (internal)      (internal)        (internal)     (internal)
```

**Only ports 80 and 443 are exposed to the host.** All services communicate over the `appnet` Docker network. The proxy container handles nginx, SSL/TLS (Let's Encrypt or self-signed), and routing.

---

## Quick Start

### Automated (Recommended)

```bash
# On fresh Ubuntu 22.04+ / Debian 11+ VM:
sudo ./deploy/vm-bootstrap.sh
```

The bootstrap script installs Docker, configures firewall (SSH + 80/443), deploys all services, and starts the proxy. See [BOOTSTRAP_GUIDE.md](./BOOTSTRAP_GUIDE.md) for details.

### Manual

```bash
# 1. Install Docker (https://docs.docker.com/engine/install/)

# 2. Clone and configure
git clone https://github.com/CognitivTrust/platform.git
cd platform
cp .env.example .env
# Edit .env with your secrets

# 3. Start everything
docker compose up -d --build

# 4. Access
#   IP mode:     https://<ip>/       https://<ip>/app/    https://<ip>/api/
#   Domain mode: https://example.com  https://app.example.com  ...
```

---

## Two Modes

### IP Mode (default — no config needed)

All `DOMAIN_*` variables empty. The proxy generates a self-signed TLS cert and uses path-based routing:

| Path | Service |
|------|---------|
| `/` | Marketing website |
| `/app/` | Platform SPA |
| `/api/` | Backend API |
| `/mcp/` | MCP Gateway |

### Domain Mode

Set in `.env`:

```bash
DOMAIN_WEBSITE=example.com
DOMAIN_PLATFORM=app.example.com
DOMAIN_API=api.example.com
DOMAIN_MCP=mcp.example.com
SSL_EMAIL=admin@example.com
```

Each domain gets its own HTTPS server block. Let's Encrypt certificates are obtained automatically on first startup and renewed every 12 hours.

---

## Services

| Service | Image | Description |
|---------|-------|-------------|
| **proxy** | `cognitivtrust/proxy` | Nginx + Certbot, single entry point on :80/:443 |
| **backend** | `cognitivtrust/backend` | FastAPI REST API |
| **frontend** | `cognitivtrust/frontend` | React SPA served by nginx |
| **website** | `cognitivtrust/website` | Next.js marketing site |
| **mcp-gateway** | `cognitivtrust/mcp-gateway` | MCP protocol gateway with SSE |
| **celery-worker** | `cognitivtrust/backend` | Async task execution (shares backend image) |
| **celery-beat** | `cognitivtrust/backend` | Periodic scheduler (shares backend image) |
| **redis** | `redis:7-alpine` | Cache, sessions, Celery result backend |
| **rabbitmq** | `rabbitmq:3-management-alpine` | Message broker for Celery |

---

## Persistent Volumes

All data uses bind mounts under `./volumes/` — survives `docker compose down -v`:

| Path | Data |
|------|------|
| `volumes/proxy/certs/` | Self-signed certificates |
| `volumes/proxy/letsencrypt/` | Let's Encrypt certificates + renewal config |
| `volumes/proxy/logs/` | Nginx access/error logs |
| `volumes/redis/` | Redis AOF persistence |
| `volumes/rabbitmq/` | RabbitMQ queues and state |
| `volumes/backend/` | Backend working data + file uploads |
| `volumes/celerybeat/` | Celery Beat schedule |

---

## Environment

```bash
cp .env.example .env
```

Key variables:

| Variable | Purpose |
|----------|---------|
| `DOMAIN_WEBSITE` | Domain for marketing site (empty = IP mode) |
| `DOMAIN_PLATFORM` | Domain for platform app |
| `DOMAIN_API` | Domain for backend API |
| `DOMAIN_MCP` | Domain for MCP gateway |
| `SSL_EMAIL` | Email for Let's Encrypt registration |
| `PUBLIC_IP` | Server public IP (for self-signed cert SAN) |
| `API_BASE` | Public backend URL — used for OAuth callbacks (see below) |
| `FRONTEND_URL` | Public frontend URL — used for post-OAuth redirects |
| `IMAGE_REGISTRY` | `cognitivtrust` (Docker Hub) or `ghcr.io/cognitivtrust` |
| `IMAGE_TAG` | Docker image version tag |
| `DATABASE_URL` | Postgres connection string |
| `JWT_SECRET` | Token signing secret |

### OAuth / Redirect URLs

OAuth providers (GitHub, Google, Azure DevOps, Slack) need callback URLs registered in their developer consoles. These are built from `API_BASE`:

```
{API_BASE}/v1/auth/oauth/{provider}/callback
```

**Set `API_BASE` to the public URL the browser/IdP can reach:**

| Mode | `API_BASE` | `FRONTEND_URL` | Example GitHub Callback |
|------|-----------|----------------|------------------------|
| IP-only (proxy) | `https://<your-ip>/api` | `https://<your-ip>/app` | `https://136.114.238.214/api/v1/auth/oauth/github/callback` |
| Domain mode | `https://api.yourdomain.com` | `https://app.yourdomain.com` | `https://api.yourdomain.com/v1/auth/oauth/github/callback` |

> In IP-only mode, the proxy strips `/api` before forwarding to the backend.
> All OAuth callback URLs must include the `/api` prefix.

For the complete vendor setup guide, see [docs/For-Developers/integrations/](../docs/For-Developers/integrations/).

---

## Local Development

**Pull pre-built images from GHCR (recommended):**

```bash
# Authenticate with GHCR (one-time)
echo "$GITHUB_TOKEN" | docker login ghcr.io -u YOUR_GITHUB_USERNAME --password-stdin

# Pull and start — no build step needed
IMAGE_REGISTRY=ghcr.io/cognitivtrust IMAGE_TAG=develop \
  docker compose -f docker-compose.yml -f docker-compose.dev.yml pull
IMAGE_REGISTRY=ghcr.io/cognitivtrust IMAGE_TAG=develop \
  docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

**Or build from source:**

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build
```

```bash
# Access via proxy
# https://localhost/        → website
# https://localhost/app/    → frontend
# https://localhost/api/    → backend API
```

---

## SSL / Certificates

SSL is handled entirely by the **proxy container**. No host-level nginx or certbot needed.

- **Domain mode**: Auto-obtains Let's Encrypt certs on startup, renews every 12h
- **IP mode**: Auto-generates self-signed cert with SAN for the server IP
- **Certs persist** in `volumes/proxy/letsencrypt/` and `volumes/proxy/certs/`

```bash
# Force renewal
docker compose exec proxy certbot renew --force-renewal
docker compose exec proxy nginx -s reload

# View current nginx config
docker compose exec proxy cat /etc/nginx/conf.d/default.conf
```

See [proxy/README.md](./proxy/README.md) for full proxy documentation.

---

## Health Checks

```bash
# Proxy health
curl http://localhost/nginx-health

# Per-service health (IP mode)
curl -k https://localhost/health/website
curl -k https://localhost/health/frontend
curl -k https://localhost/health/backend
curl -k https://localhost/health/mcp
```

---

## Monitoring

```bash
docker compose logs -f proxy        # Proxy / SSL logs
docker compose logs -f backend      # API logs
docker compose logs -f celery-worker # Task execution
docker compose ps                   # Service status
docker stats --no-stream            # Resource usage
tail -f volumes/proxy/logs/access.log  # Nginx access log
```

---

## Troubleshooting

### 502 Bad Gateway

A backend service is not yet healthy:

```bash
docker compose ps                    # Check status
docker compose logs <service-name>   # Check logs
```

### SSL certificate issues

```bash
docker compose logs proxy | grep certbot  # Check certbot output
docker compose exec proxy certbot certificates  # List certs
```

### Port conflict on 80/443

```bash
# Check what's using the port
sudo ss -tlnp | grep -E ':80|:443'

# Stop host nginx if running
sudo systemctl stop nginx
sudo systemctl disable nginx
```

### Reset proxy

```bash
docker compose up -d --force-recreate proxy
```

---

## CI/CD Deployment

The GitHub Actions pipeline in `.github/workflows/cicd.yml` automates deployments to three environments.

### How it works

**Tests, Docker builds, and the env-var coverage check run on every push** — regardless of what changed. Deployments only fire when you explicitly bump the version for the target environment.

### Branch → Environment mapping

| Branch | Environment | URL |
|--------|-------------|-----|
| `local-develop-v2` | LOCAL-DEV | `<PUBLIC_IP>` |
| `develop-v2` | DEMO | `dev-app.cognitivtrust.com` |
| `main-v2` | PRODUCTION | `app.cognitivtrust.com` |

### Batch deployment gate — `deploy/DEPLOY_VERSION`

Each environment has its own version line:

```
LOCAL_DEV_VERSION=1.0.7      ← gates local-develop-v2 → LOCAL-DEV
DEMO_VERSION=1.1.0           ← gates develop-v2 → DEMO
PRODUCTION_VERSION=1.1.0     ← gates main-v2 → PRODUCTION
```

**Bumping a version line is what triggers that environment's deployment.**

### Deployment workflow

**1. Develop and iterate on `local-develop-v2`**

Commit features normally. Bump `LOCAL_DEV_VERSION` whenever you want to redeploy:

```bash
# In deploy/DEPLOY_VERSION, bump LOCAL_DEV_VERSION:
LOCAL_DEV_VERSION=1.0.8
LOCAL_DEV_DATE=2026-05-15
LOCAL_DEV_DESCRIPTION=fix auth redirect + rate limiting

git commit -am "release: local-dev v1.0.8 — auth redirect + rate limiting"
git push
# → CI: tests + build + deploys LOCAL-DEV only
```

**2. Promote a batch to DEMO**

```bash
# Merge features into develop-v2, then in a single commit bump DEMO_VERSION:
git checkout develop-v2
git merge local-develop-v2

# Edit deploy/DEPLOY_VERSION:
DEMO_VERSION=1.1.0
DEMO_DATE=2026-05-15
DEMO_DESCRIPTION=auth + dashboard batch for stakeholder review

git commit -am "release: demo v1.1.0 — auth + dashboard batch"
git push
# → CI: tests + build + deploys DEMO only
```

**3. Promote to PRODUCTION after sign-off**

```bash
# Merge develop-v2 into main-v2, then bump PRODUCTION_VERSION:
git checkout main-v2
git merge develop-v2

# Edit deploy/DEPLOY_VERSION:
PRODUCTION_VERSION=1.1.0
PRODUCTION_DATE=2026-05-16
PRODUCTION_DESCRIPTION=auth + dashboard — signed off by QA

git commit -am "release: v1.1.0 — auth + dashboard"
git push
# → CI: tests + build + deploys PRODUCTION only
```

**4. Sync-back (never re-deploys)**

When you merge `main-v2 → develop-v2` to keep branches aligned:

```bash
git checkout develop-v2
git merge main-v2
git push
# → CI: tests + build only
# DEMO does NOT redeploy because DEMO_VERSION didn't change in this push
```

### Manual deploy via GitHub UI

Go to **Actions → CI/CD Pipeline → Run workflow** and select the target branch. `workflow_dispatch` always deploys, ignoring version lines.

### Adding a new environment variable

1. Add the variable or secret to the GitHub environment settings (**Settings → Environments → \<env\> → Secrets / Variables**)
2. For secrets that need to reach the server, add an `_S_<VAR_NAME>` line to `.github/workflows/deploy-env.yml`
3. The `check-env-vars` CI job will warn in the Actions UI if a variable is referenced in code but not configured

### Deploy history log

Every successful deploy appends to `~/platform/deploy-history.log` on the VM:

```
2026-05-16T10:00:00Z | v1.1.0 | sha256-abc | a1b2c3d | Deploy successful | main-v2 | ghcr
```

```bash
# On the VM:
tail -20 ~/platform/deploy-history.log
```

---

## Documentation

| Document | Description |
|----------|-------------|
| [DEPLOY_VERSION](./DEPLOY_VERSION) | Batch deployment gate — per-environment version control |
| [DEPLOYMENT_CHECKLIST.md](./DEPLOYMENT_CHECKLIST.md) | Pre-deployment and CI/CD checklist |
| [proxy/README.md](./proxy/README.md) | Proxy service architecture and operations |
| [BOOTSTRAP_GUIDE.md](./BOOTSTRAP_GUIDE.md) | Full VM bootstrap walkthrough |
| [nginx-examples/README.md](./nginx-examples/README.md) | Advanced nginx configuration examples |

**Last Updated:** 2026-05-14
