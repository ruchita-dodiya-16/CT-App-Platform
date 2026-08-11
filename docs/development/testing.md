---
title: Testing Guide
tags: [testing, pytest, vitest, coverage, backend, frontend, docker]
---

# Testing Guide

## Backend Tests (pytest)

### Prerequisites

1. Docker running with the dev Postgres container:
   ```bash
   docker compose -f docker-compose.dev.yml up -d postgres
   ```
   The test suite auto-creates the `ct_platform_test` database on first run. Or pre-create:
   ```bash
   docker exec postgres psql -U ct_user -d postgres -c "CREATE DATABASE ct_platform_test OWNER ct_user;"
   ```

2. Python environment from `backend/` (see [Python setup](python-setup.md) for pyenv + venv):
   ```bash
   cd backend
   source .venv/bin/activate
   pip install -r requirements.txt -r requirements-test.txt
   ```

### Running Tests

```bash
cd backend

# Run all tests
python -m pytest tests/ -q

# With coverage report
python -m pytest tests/ --cov --cov-report=term-missing -q

# Single file
python -m pytest tests/test_auth_service.py -v

# Use Testcontainers (auto-spins up Postgres — no manual Docker step)
PYTEST_EPHEMERAL_POSTGRES=1 python -m pytest tests/ -q

# Use existing external DB (disable testcontainers)
PYTEST_EPHEMERAL_POSTGRES=0 python -m pytest tests/ -q
```

### Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `TEST_DATABASE_URL` | `postgresql+psycopg://ct_user:ct_pass@localhost:5432/ct_platform_test` | Override test DB |
| `PYTEST_EPHEMERAL_POSTGRES` | `1` | Try Testcontainers; `0` = use external DB |
| `PYTEST_USE_EXTERNAL_DB` | — | `1` = always use external DB |

> **Note**: The conftest resets `DB_HOST=""` before importing the app so the Docker Compose `.env` value (`DB_HOST=postgres`) doesn't redirect tests to the in-container hostname.

### Coverage Target

≥ **87%** (enforced in the pre-push hook with `--cov-fail-under=87`).

Packages measured: `services`, `api`, `core`, `tasks`, `database`, `utils` (as configured in `backend/.coveragerc`).

To run the full coverage check locally:

```bash
cd backend

# Inside the Docker stack (uses the postgres service)
docker compose exec backend bash -c "
  TEST_DATABASE_URL=postgresql+psycopg://ct_user:ct_pass@postgres:5432/cognitivtrust \
  python3 -m pytest tests/ -q --timeout=120 \
    --cov=services --cov=api --cov=core --cov=tasks --cov=database --cov=utils \
    --cov-config=.coveragerc --cov-report=term-missing --cov-fail-under=87
"
```

---

## Frontend Tests (Vitest)

### Running Tests

```bash
cd frontend

# Install deps (first time)
npm install

# Run all tests
npm test

# With coverage report
npm run test:coverage

# Watch mode (re-runs on file changes)
npm run test:watch
```

Test files live in `src/test/`. Uses [Vitest](https://vitest.dev/) + `@testing-library/react`.

---

## Test Structure

### Backend

| Location | What it tests |
|----------|--------------|
| `tests/test_auth_service.py` | Authentication service logic |
| `tests/test_governance_api_mocked.py` | Governance API endpoints (mocked AI) |
| `tests/test_governance_tasks.py` | Celery governance tasks |
| `tests/test_pr_analysis_tasks.py` | PR analysis pipeline tasks |
| `tests/test_webhook_routes.py` | Webhook ingestion and processing |
| `tests/test_v1_plugins_routes.py` | Plugin API routes |
| `tests/plugins/test_chat_ticket_plugins.py` | Chat and ticket plugin tests |
| `tests/plugins/test_slack_plugin.py` | Slack plugin unit tests |
| `tests/plugins/test_github_plugin.py` | GitHub plugin metadata and capabilities (App mode) |
| `tests/test_github_app_token_manager.py` | JWT generation, token caching, refresh, distributed lock |
| `tests/test_github_app_webhook.py` | GitHub App webhook endpoint — signature, lifecycle events |
| `tests/test_github_plugin_app_mode.py` | GitHubPlugin connect/disconnect, credential flow, multi-org |
| `tests/test_login_scopes.py` | GitHub OAuth login scopes are identity-only |
| `tests/test_oauth_scopes.py` | OAuth provider scope assertions |
| `tests/test_oauth_providers_extended.py` | Extended OAuth provider tests |
| `tests/test_vcs_and_threat_services.py` | VCSIntegrationService including `get_valid_token()` |
| `tests/test_production_hardening.py` | Production hardening regression tests |
| `tests/test_extended_tasks.py` | Extended task coverage |
| `tests/test_password_reset_routes.py` | Forgot/reset/change password, `must_change_password` login flag, `reset_url` absolute-URL construction from proxy headers |
| `tests/test_invitation_management.py` | List/cancel invitations, seat limits (service-level enforcement), email domain enforcement, admin password reset, invitation expiry, `GET /invitations/{token}` returning `is_accepted`/`is_expired` flags |
| `tests/test_env_filtering.py` | Per-environment PostHog/Sentry metric scoping in daily digest |
| `tests/test_pr_analysis_service.py` | `dispatch_baseline_analysis` self-guarding dedup gate, `_get_active_baseline_run` helper, `is_baseline_in_progress` consistency |
| `tests/test_pr_analysis_fanout.py` | Fanout with baseline dedup (`existing=True` path), reconcile and manual run-analysis chain |
| `tests/test_projects_routes_extended.py` | Run-analysis route 409 via `dispatch_baseline_analysis`, Redis lock dedup |
| `tests/test_organization_service.py` | `update_settings` new-dict assignment (SQLAlchemy mutation fix), null-value key removal, partial-update key preservation |
| `tests/test_organizations_environments_coverage.py` | `_build_env_list` helper, `GET`/`PATCH /{org_id}/environments` (ordering + custom envs), `POST /{org_id}/members/invite` (role hierarchy, 400/403), `GET/POST /invitations/{token}`, `GET /{org_id}/invitations` |
| `tests/test_projects_routes_extended_v2.py` | `delete_project`, `run_analysis` (success/409/503/lock timeout), `get_baseline_run_status` (cached/fallback/pending), `upload_runtime_config` (dedup), `delete_runtime_config`, `update_config_status`, `update_repo_branch` |
| `tests/test_auth_routes_extended_v2.py` | `forgot_password` (token storage, OAuth skip, generic response), `reset_password` (all error branches + profile cleanup), `change_password` (voluntary and forced modes) |
| `tests/test_utils_coverage.py` | `utils/pagination`, `utils/security`, `utils/responses`, `utils/error_handler` (pattern matching, sanitize, format, error classes), `utils/encryption` (with and without Fernet key) |

### Frontend

| Location | What it tests |
|----------|--------------|
| `src/test/auth-interceptor.test.js` | Auth token refresh interceptor |
| `src/test/governance-traces.test.js` | Governance traces component |
| `src/test/project-polling.test.js` | Project status polling |
| `src/test/utils.test.js` | Utility functions |

---

## Local Plugin Testing (ngrok)

For testing webhook delivery locally:

1. Start your local stack
2. Install and run ngrok:
   ```bash
   ngrok http 8000
   ```
3. Copy the HTTPS URL (e.g. `https://abc123.ngrok.io`)
4. Set `API_BASE=https://abc123.ngrok.io` in `.env`
5. Restart backend: `docker compose up -d backend`

**GitHub App** — Update the webhook URL in GitHub App settings:
`https://abc123.ngrok.io/v1/plugins/github/webhooks`

**Other providers** (Slack, Azure DevOps) — Configure webhooks to point to:
`https://abc123.ngrok.io/v1/plugins/{provider}/webhooks?org_id=<id>`

### Running GitHub App Tests Without Real GitHub Credentials

The GitHub App test suite uses mocks throughout and does not require a real GitHub App. Run them with:

```bash
cd backend
python -m pytest tests/test_github_app_token_manager.py \
                 tests/test_github_app_webhook.py \
                 tests/test_github_plugin_app_mode.py \
                 tests/test_login_scopes.py -v
```

---

## Brain & PRS tests

### brain-api (pytest)

From the Brain API package root:

```bash
cd backend/brain/api
pip install -r requirements.txt -r requirements-test.txt  # if not already installed

# All v2 PRS tests
python -m pytest tests/v2/ -v

# Readiness scoring unit tests (linkers)
cd ../linkers
python -m pytest tests/test_readiness_scorer_pure.py tests/test_change_edge_linker_readiness.py -v
```

Key suites added/updated for PRS v2 (2026-05-21 — 2026-05-25):

| Path | Covers |
|------|--------|
| `tests/v2/test_changes_readiness_v2.py` | Change readiness, explain, flag gating |
| `tests/v2/test_projects_readiness_v2.py` | Project rollup, projection |
| `tests/v2/test_presentation_broker.py` | Presentation broker |
| `tests/v2/test_brain_read_proxy.py` (platform) | `/v2` proxy JWT and path safety |

### Frontend (Vitest)

```bash
cd frontend
npm test -- src/components/readiness
```

### End-to-end smoke

After `init_stack.sh`:

```bash
bash backend/brain/tools/smoke.sh
JWT=$(bash backend/brain/tools/print_dev_jwt.sh)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v2/changes?limit=5&org_id=1" | jq .
```

See [PRS v2 Rollout — validation checklist](../features/governance/prs-v2-rollout.md#validation-checklist) and `backend/brain/DEPLOYMENT.md` / `backend/brain/TESTING_GUIDE.md` in the repo.

---

## IDE hook protocol (Claude Code & Cursor)

Deterministic Node harness for `extension/sidecar/hook.js` — no Docker, no pytest:

```bash
cd extension/tests/hook-protocol
node run-all.js
```

Covers mock-backend scenarios for **Claude** (`run-scenarios.js`) and **Cursor**
(`run-cursor-scenarios.js`), plus optional real-backend cross-checks. See
[Hook protocol testing](../features/ide-integration/hook-protocol-testing.md).

---

## See Also

- [Development Quick Start](quick-start.md)
- [Brain & PRS tests](#brain--prs-tests)
- [Deployment — running tests locally](../operations/deployment.md#running-tests-locally)
- [PRS validation checklist](../features/governance/prs-v2-rollout.md#validation-checklist)
- [Plugin System — plugin test structure](../features/plugin-system/developer-guide.md#step-5-testing)
- [Hook protocol testing — Claude & Cursor](../features/ide-integration/hook-protocol-testing.md)
