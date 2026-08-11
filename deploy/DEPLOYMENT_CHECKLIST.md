# Deployment Checklist

Use this checklist when deploying CognitivTrust to any environment.

---

## CI/CD Batch Deployment (standard flow)

Deployments are controlled by the `deploy/DEPLOY_VERSION` file. Tests, builds, and
env-var checks run on every push. Only when you bump the relevant version line does
the corresponding environment deploy.

### Pre-flight — before bumping any version

- [ ] All features/fixes are committed and pushed to the target branch
- [ ] Pre-push hook ran without errors (backend tests ≥ 85% coverage)
- [ ] CI tests (FE + MCP) are green on the target branch
- [ ] No `::warning::` annotations in the `Check env var coverage` CI job
- [ ] No pending database migrations other than the ones being shipped

### Bumping the version and deploying

| Target | Branch | Version line to bump |
|--------|--------|----------------------|
| LOCAL-DEV | `local-develop-v2` | `LOCAL_DEV_VERSION` |
| DEMO | `develop-v2` | `DEMO_VERSION` |
| PRODUCTION | `main-v2` | `PRODUCTION_VERSION` |

```bash
# Edit deploy/DEPLOY_VERSION — bump only the target environment's version:
LOCAL_DEV_VERSION=1.0.8        # or DEMO_VERSION / PRODUCTION_VERSION
LOCAL_DEV_DATE=2026-05-14
LOCAL_DEV_DESCRIPTION=short description of what's in this batch

git commit -am "release: local-dev v1.0.8 — <description>"
git push
```

### Verify in GitHub Actions

- [ ] `prepare` job shows `Deploy gates: LOCAL=true(1.0.8)` (or the correct env)
- [ ] The target `deploy-*` job is **not** skipped
- [ ] Rolling deploy, Alembic migration, and health check all succeed
- [ ] Slack notification shows `:rocket: Production v1.x.x` (or the correct env)

### Post-deploy verification

- [ ] Health check endpoints respond: `curl -k https://<host>/health/backend`
- [ ] Log in to the application and verify the deployed features work
- [ ] Check deploy history: `tail -5 ~/platform/deploy-history.log` (on VM)
- [ ] No errors in container logs: `docker compose logs --tail=50`

---

---

## Infrastructure

### Virtual Machine
- [ ] Fresh Ubuntu 22.04+ or Debian 11+ installed
- [ ] Minimum 4GB RAM (8GB recommended)
- [ ] Minimum 20GB disk space (50GB+ recommended)
- [ ] 2+ CPU cores
- [ ] Public IP address assigned
- [ ] SSH access configured

### Network
- [ ] Firewall allows inbound on ports **22, 80, 443** only
- [ ] No other services bound to ports 80 or 443
- [ ] Server can reach `ghcr.io` (GitHub Container Registry) and Let's Encrypt

---

## Domain Setup (skip for IP mode)

- [ ] DNS A records created pointing to server IP
- [ ] DNS propagation verified (`dig example.com +short`)
- [ ] Email address ready for Let's Encrypt

```
example.com         A    203.0.113.45
app.example.com     A    203.0.113.45
api.example.com     A    203.0.113.45
mcp.example.com     A    203.0.113.45
```

---

## Credentials

### Required
- [ ] **Anthropic API Key** — AI features
- [ ] **OAuth credentials** — Google and/or GitHub Client ID + Secret

### Optional
- [ ] Logfire Token — observability
- [ ] Sentry DSN — error tracking
- [ ] PostHog API Key — analytics
- [ ] `SLACK_CONTACT_WEBHOOK_URL` — application contact-form notifications
- [ ] `SLACK_BUILD_WEBHOOK_URL` — CI/CD build and deploy alerts to `#ci-builds` (GitHub repo secret)

---

## Installation

### Step 1: Run bootstrap (or manual Docker setup)

```bash
sudo ./deploy/vm-bootstrap.sh
```

### Step 2: Configure secrets

```bash
# Bootstrap script installs to /opt/cognitivtrust; CI/CD automated deploys use ~/platform
nano /opt/cognitivtrust/.env
# Set: ANTHROPIC_API_KEY, OAuth creds, IMAGE_REGISTRY=ghcr.io/cognitivtrust, etc.
```

### Step 3: Restart services

```bash
cd /opt/cognitivtrust
docker compose restart
```

### Step 4: Create admin user

```bash
docker compose exec backend python manage.py create-superuser \
  --email admin@example.com \
  --password "YourSecurePassword" \
  --name "Admin" \
  --org-name "My Organization" \
  --org-slug "my-org"
```

---

## Post-Deployment Verification

### Service Access
- [ ] Proxy healthy: `curl http://localhost/nginx-health`
- [ ] Website loads: `curl -k https://localhost/`
- [ ] Platform loads: `curl -k https://localhost/app/`
- [ ] API responds: `curl -k https://localhost/api/health`
- [ ] Can log in with admin credentials

### SSL (domain mode)
- [ ] HTTPS works for all domains
- [ ] HTTP redirects to HTTPS
- [ ] No certificate warnings in browser

### System Health
- [ ] All containers running: `docker compose ps`
- [ ] No errors in logs: `docker compose logs --tail=50`
- [ ] Firewall active: `sudo ufw status`
- [ ] Disk space available: `df -h`

---

## Troubleshooting

| Symptom | Fix |
|---------|-----|
| Script fails | Check `/var/log/ct-setup-*.log` |
| Port 80/443 in use | `sudo systemctl stop nginx` |
| SSL cert fails | Verify DNS, check `docker compose logs proxy` |
| 502 Bad Gateway | Service not healthy: `docker compose ps` |
| Can't access services | Check firewall: `sudo ufw status verbose` |

---

## GHCR Access (CI/CD)

- [ ] **GHCR package permissions** — for each package (`backend`, `frontend`, `mcp-gateway`, `website`, `proxy`):
  Go to https://github.com/orgs/CognitivTrust/packages → package → Package settings → Manage Actions access → Add `platform` repo with **Write** role
- [ ] **Org workflow permissions** — https://github.com/organizations/CognitivTrust/settings/actions → Workflow permissions → **Read and write**

## Adding a New Environment Variable

When a developer adds a new `os.getenv("VAR")` call or `import.meta.env.VITE_VAR` reference:

- [ ] Add the secret/variable to **Settings → Environments → \<env\> → Secrets** or **Variables**
- [ ] If it must reach the server: add an `_S_<VAR_NAME>: ${{ secrets.VAR_NAME }}` line to `.github/workflows/deploy-env.yml`
- [ ] Verify the `Check env var coverage` CI job shows no warnings after your next push

## Git Hooks (local developer setup)

Each developer must install hooks once per machine:

```bash
# macOS / Linux
sh scripts/install-hooks.sh

# Windows
scripts\install-hooks.bat
```

This configures `core.hooksPath .githooks` and runs prerequisite checks (Python, Docker, pre-commit).

The pre-push hook runs backend tests with ≥ 85% coverage before every `git push`. Failures block the push.

## Security Reminders

- [ ] Change default secrets in `.env`
- [ ] Set `IMAGE_REGISTRY=ghcr.io/cognitivtrust` in `.env`
- [ ] Use OAuth for production auth
- [ ] Enable fail2ban: `sudo systemctl enable fail2ban`
- [ ] Keep system updated: `sudo apt update && sudo apt upgrade`
- [ ] Use SSH key-based auth (disable password auth)

---

## Quick reference — deploy/DEPLOY_VERSION

```
LOCAL_DEV_VERSION=1.0.7     ← bump for local-develop-v2 → LOCAL-DEV
DEMO_VERSION=1.1.0          ← bump for develop-v2 → DEMO
PRODUCTION_VERSION=1.1.0    ← bump for main-v2 → PRODUCTION
```

- Only bump the line for the environment you're deploying.
- Sync-back merges (main→develop, develop→local-dev) never re-deploy.
- `workflow_dispatch` in the GitHub UI always deploys regardless of version lines.

**Last Updated:** 2026-05-14 | **Script Version:** 5.0.0
