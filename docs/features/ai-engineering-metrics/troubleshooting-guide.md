# AI Engineering Metrics — Troubleshooting Guide

Diagnose and resolve common issues with data collection, the dashboard UI, and backend services.

---

## Contents

1. [Diagnostic Checklist (Start Here)](#1--diagnostic-checklist-start-here)
2. [IDE Hook Issues](#2--ide-hook-issues)
3. [MCP Tool Issues](#3--mcp-tool-issues)
4. [Missing or Stale Widget Data](#4--missing-or-stale-widget-data)
5. [Backend API Errors](#5--backend-api-errors)
6. [Authentication and Access Issues](#6--authentication-and-access-issues)
7. [Dashboard UI Issues](#7--dashboard-ui-issues)
8. [Docker / Infrastructure Issues](#8--docker--infrastructure-issues)
9. [Known Limitations](#9--known-limitations)
10. [Where to Get Help](#10--where-to-get-help)

---

## 1 · Diagnostic Checklist (Start Here)

Run through these checks in order before diving into individual sections.

### Step 1 — Platform health

```bash
# Check all services are running
docker compose ps

# Confirm backend is healthy
curl -sk https://localhost/api/health | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['status'])"
# Expected: "healthy"

# Confirm MCP gateway is healthy
curl -sk https://localhost/health/mcp | python3 -c "import sys,json; d=json.load(sys.stdin); print(d['status'])"
# Expected: "healthy" or "ok"
```

### Step 2 — Token validity

```bash
TOKEN="<paste your JWT here>"
curl -sk -H "Authorization: Bearer $TOKEN" https://localhost/api/v1/auth/me \
  | python3 -c "import sys,json; u=json.load(sys.stdin); print(u.get('email'), u.get('org_id'))"
# Expected: your email address and a non-null org_id
```

### Step 3 — Data presence

```bash
docker exec -i $(docker compose ps -q postgres) psql -U platform platform -c \
  "SELECT COUNT(*) FROM agent_traces;"
# Expected: > 0 if any hooks have fired
```

### Step 4 — Metrics API response

```bash
curl -sk -H "Authorization: Bearer $TOKEN" \
  "https://localhost/api/v1/metrics/engineering?period=30d&no_cache=true" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(list(d.keys()))"
# Expected: list of metric keys including 'spend', 'acceptance', 'lead_time', etc.
```

If all four steps pass, the platform is healthy. Jump to the section that matches your specific symptom.

---

## 2 · IDE Hook Issues

### 2.1 Hook is installed but no data appears

**Symptom:** The extension is installed and `cognitivtrust.enabled` is `true`, but no traces appear in the database.

**Diagnosis:**

1. Open the Cursor/VS Code Output panel (`Cmd+Shift+U`) and select **CognitivTrust** from the dropdown.
2. Look for lines like `[CognitivTrust] Sending trace...` or any error messages.

**Common causes and fixes:**

| Cause | Fix |
|-------|-----|
| `cognitivtrust.apiUrl` points to wrong host | Set it to `https://localhost` (no trailing slash) |
| Self-signed certificate not trusted | The extension accepts self-signed certs by default; if it does not, add `"cognitivtrust.allowInsecure": true` to settings |
| `cognitivtrust.apiKey` is expired or wrong | Generate a new key from **Settings → API Keys** in the dashboard |
| `cognitivtrust.orgId` is wrong | Check your `org_id` by calling `GET /api/v1/auth/me` and update the setting |
| Hook fires but backend is down | Confirm `docker compose ps` shows `backend` as `Up (healthy)` |

### 2.2 Partial data — some events missing

**Symptom:** Some traces appear but certain event types (e.g. `afterFileEdit`) are never recorded.

**Diagnosis:** Check which event types are enabled in the extension. In VS Code settings:

```json
{
  "cognitivtrust.hooks.beforeFileEdit": true,
  "cognitivtrust.hooks.afterAgentResponse": true,
  "cognitivtrust.hooks.postToolUse": true,
  "cognitivtrust.hooks.afterShellExecution": true
}
```

If a hook type key is absent or `false`, those events are silently skipped.

### 2.3 `generation_outcome` always shows as "unknown"

**Symptom:** Acceptance Rate widget is always 0% or shows "unknown" for all traces.

**Cause:** The hook version does not yet emit the `generation_outcome` field, or `infer_outcomes_task` has not run.

**Fix:**
1. Update the CognitivTrust extension to the latest version.
2. The Celery Beat task `infer_outcomes_task` runs every 6 hours and backfills outcomes from surrounding context. Wait for the next cycle or trigger it manually:

```bash
docker exec -it $(docker compose ps -q celery-beat) \
  python -c "from tasks.governance_tasks import infer_outcomes_task; infer_outcomes_task.delay()"
```

3. Alternatively, you can explicitly provide `generation_outcome` in the hook payload:

```json
{
  "generation_outcome": "accepted",
  ...
}
```

Valid values: `accepted`, `rejected`, `partial`, `unknown`.

---

## 3 · MCP Tool Issues

### 3.1 MCP is not registered / `mcp/health` returns 404

**Symptom:** `curl https://localhost/health/mcp` returns 404 or connection refused.

**Diagnosis:**

```bash
docker compose ps mcp-gateway
# Expected: Up (healthy)
```

If the container is stopped, restart it:

```bash
docker compose up -d mcp-gateway
```

### 3.2 MCP tool calls return 401 Unauthorized

**Symptom:** Calling `report_agent_trace` via MCP returns an auth error.

**Fix:** The MCP server uses Bearer token auth. Ensure your Cursor MCP configuration includes the auth header:

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "streamableHttp",
      "url": "https://localhost/mcp/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT_TOKEN>"
      }
    }
  }
}
```

> The token is the same JWT you use for the REST API. Retrieve it from **Settings → API Keys** or by inspecting the `Authorization` header in your browser's DevTools while logged into the dashboard.

### 3.3 `report_agent_trace` succeeds but data does not appear in dashboard

**Symptom:** The MCP tool call returns `{ "success": true }` but no new trace shows in metrics.

**Cause:** The trace was written to `agent_traces` but the metrics API is serving a cached response.

**Fix:** Add `no_cache=true` to the metrics request to bypass Redis:

```bash
curl -sk -H "Authorization: Bearer $TOKEN" \
  "https://localhost/api/v1/metrics/engineering?period=30d&no_cache=true"
```

For the dashboard, perform a hard refresh (`Cmd+Shift+R`) after waiting ~30 seconds. The dashboard does not yet expose a cache-bypass button.

---

## 4 · Missing or Stale Widget Data

### 4.1 Widget shows "No data available"

**Symptom:** One or more widgets display an empty state even though you expect data.

**Diagnosis tree:**

```
Is this a MetricsSnapshot-backed widget?
(Spend Trend, Defect Rate, Code Turnover, Waste Report, Waste Pattern Card)
  YES → Has Celery Beat run in the last 6 hours?
          → docker exec celery-beat python -c "from tasks... materialize_metrics_task.delay()"
          → Wait for completion and refresh

  NO  → Is there data in agent_traces for the selected period?
          → SELECT COUNT(*) FROM agent_traces WHERE created_at > NOW() - INTERVAL '30 days';
          → If 0: hook is not firing — see Section 2
          → If > 0: check the specific widget's data source below
```

**Widget → data source map:**

| Widget | Primary Table | Check Query |
|--------|--------------|-------------|
| Acceptance Rate | `agent_traces.generation_outcome` | `SELECT generation_outcome, COUNT(*) FROM agent_traces GROUP BY 1` |
| Lead Time | `pr_analysis_runs` + `agent_traces` | `SELECT COUNT(*) FROM pr_analysis_runs WHERE merged_at IS NOT NULL` |
| Spend Trend | `metrics_snapshots` (category: `spend`) | `SELECT COUNT(*) FROM metrics_snapshots WHERE category='spend'` |
| Defect Rate | `metrics_snapshots` (category: `defect_rate`) | `SELECT COUNT(*) FROM metrics_snapshots WHERE category='defect_rate'` |
| PR Lifecycle Compare | `pr_analysis_runs` | `SELECT COUNT(*) FROM pr_analysis_runs` |
| PR Lineage Chain | `pr_lineage` | `SELECT COUNT(*) FROM pr_lineage` |
| Code Attribution | `code_attributions` | `SELECT COUNT(*) FROM code_attributions` |
| Developer Spotlight | `agent_traces` joined `org_members` | `SELECT COUNT(DISTINCT user_id) FROM agent_traces` |
| Team Summary | `agent_traces` | `SELECT COUNT(*) FROM agent_traces` |
| Waste Report | `waste_patterns` | `SELECT COUNT(*) FROM waste_patterns` |

All `psql` commands run against the platform database inside the postgres container:

```bash
docker exec -i $(docker compose ps -q postgres) psql -U platform platform -c "<query>"
```

### 4.2 Data is present but outdated (stale cache)

**Symptom:** You just inserted data or made a code change, but the API still returns old values.

**Cause:** Redis caches most metric responses for a short TTL. In some widgets the cache is longer for snapshot-backed data.

**Fix:**

```bash
# Option 1: Call the API with no_cache=true
curl -sk -H "Authorization: Bearer $TOKEN" \
  "https://localhost/api/v1/metrics/engineering?period=30d&no_cache=true"

# Option 2: Flush the metrics cache in Redis
docker exec -it $(docker compose ps -q redis) redis-cli FLUSHDB
```

> **Warning:** Flushing the entire Redis DB also evicts session tokens and task deduplication keys. Use `no_cache=true` in production.

### 4.3 PR Lineage widget shows no chains

**Symptom:** The PR Lineage Chain widget is empty despite PRs existing.

**Cause:** Lineage is built by a Celery Beat task (`backfill_pr_lineage_task`) that runs every 6 hours, or by the PR webhook handler at merge time. If webhooks are not configured, lineage must be built manually.

**Fix — trigger manual lineage build:**

```bash
docker exec -it $(docker compose ps -q backend) python3 - <<'EOF'
from backend.db.session import SessionLocal
from backend.services.metrics.pr_lineage_service import build_lineage
from backend.models.pr_models import PRAnalysisRun
from backend.models.project_models import Project

db = SessionLocal()
prs = db.query(PRAnalysisRun).all()
for pr in prs:
    proj = db.query(Project).filter_by(id=pr.project_id).first()
    if proj:
        build_lineage(db, org_id=proj.organization_id, pr=pr)
db.commit()
db.close()
print("Done")
EOF
```

### 4.4 Metrics Snapshot widgets have no data after 6+ hours

**Symptom:** Widgets backed by `metrics_snapshots` (Spend Trend, Defect Rate, etc.) are still empty after the Celery Beat cycle should have run.

**Diagnosis:**

```bash
# Check Celery Beat logs for errors
docker compose logs celery-beat --tail=50

# Check Celery Worker logs for task failures
docker compose logs celery-worker --tail=50

# Confirm the task has registered
docker exec -it $(docker compose ps -q celery-beat) \
  celery -A celery_app inspect registered | grep materialize
```

**Common causes:**

| Cause | Fix |
|-------|-----|
| Celery Beat container crashed or unhealthy | `docker compose restart celery-beat` |
| Task import error in `celery_app.py` | Check `docker compose logs celery-beat` for ImportError |
| Worker queue backlog | `docker compose restart celery-worker` |
| No `org_id` found for materialisation | Ensure at least one organisation exists: `SELECT COUNT(*) FROM organisations;` |

---

## 5 · Backend API Errors

### 5.1 `POST /api/v1/governance/policies/analyze` returns 404

**Symptom:** Hook events return HTTP 404.

**Cause:** Old endpoint path. The correct path since v1.1 is `/api/v1/governance/policies/analyze`.

**Fix:** Update any scripts or extension config using the old path `/api/v1/governance/analyze` to the correct one.

### 5.2 `POST /api/v1/governance/policies/analyze` returns 422 Unprocessable Entity

**Symptom:** Hook payload is rejected with a validation error.

**Diagnosis:** Read the response body — it contains Pydantic field errors:

```bash
curl -sk -X POST https://localhost/api/v1/governance/policies/analyze \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"model_id":"claude-sonnet-4-5","input_tokens":100,"output_tokens":50,"conversation_id":"test"}' \
  | python3 -m json.tool
```

**Required fields in `AnalyzePayload`:**

| Field | Type | Notes |
|-------|------|-------|
| `model_id` | string | e.g. `"claude-sonnet-4-5"` |
| `input_tokens` | integer | Must be ≥ 0 |
| `output_tokens` | integer | Must be ≥ 0 |
| `conversation_id` | string | Any stable session identifier |

Optional but useful: `branch_name`, `file_path`, `prompt`, `event_type`, `generation_outcome`.

### 5.3 `GET /api/v1/metrics/developer/{user_id}` returns 404

**Symptom:** Developer Spotlight widget fails to load.

**Cause:** The correct endpoint is `/api/v1/metrics/developer/{user_id}` (singular). Older documentation referenced `/developers/` (plural).

### 5.4 `GET /api/v1/metrics/team/{team_id}` returns 404

Same as above — correct endpoint is `/api/v1/metrics/team/{team_id}` (singular, not `/teams/`).

### 5.5 `GET /api/v1/metrics/pr-lineage` returns empty list despite PR data

**Cause:** The `org_id` used in the query does not match the `organization_id` of the projects containing the PRs.

**Diagnosis:**

```bash
docker exec -i $(docker compose ps -q postgres) psql -U platform platform -c \
  "SELECT p.id, p.organization_id, COUNT(pr.id) as pr_count
   FROM projects p
   LEFT JOIN pr_analysis_runs pr ON pr.project_id = p.id
   GROUP BY p.id, p.organization_id;"
```

Confirm the `organization_id` in the query matches the `org_id` from your JWT (`GET /api/v1/auth/me`).

---

## 6 · Authentication and Access Issues

### 6.1 Login redirects to a blank page at `/app/onboarding`

**Symptom:** After clicking a magic link or OAuth callback, the browser shows a blank white page at `/app/onboarding`.

**Cause:** This was a React rendering bug where `navigate()` was called during the initial render phase. It was fixed in the current codebase (`OnboardingPage.jsx` now wraps the redirect in a `useEffect`).

**Fix:** Hard-refresh the browser (`Cmd+Shift+R`). If the issue persists, clear the browser cache for `localhost` and try again.

### 6.2 `GET /api/v1/auth/me` returns 401

**Symptom:** All API calls return Unauthorized.

**Diagnosis:**

```bash
# Decode the JWT (without verification) to check expiry
python3 -c "
import base64, json, sys
token = '<paste token here>'
payload = token.split('.')[1]
payload += '=' * (4 - len(payload) % 4)
print(json.dumps(json.loads(base64.urlsafe_b64decode(payload)), indent=2))
"
```

Check the `exp` field (Unix timestamp). If expired, log in again to obtain a fresh token.

### 6.3 Dashboard shows data from wrong organisation

**Symptom:** Metrics visible in the dashboard do not match your team's activity.

**Cause:** Your account may be a member of multiple organisations. The dashboard always shows data for the org associated with your current JWT.

**Fix:** Log out and log back in, selecting the correct organisation during login. If you can only see one org but expect another, contact your platform admin to add your account to the correct organisation.

---

## 7 · Dashboard UI Issues

### 7.1 Charts show no content / blank chart areas

**Symptom:** Widget cards render but the chart area inside them is blank or shows no bars/lines.

**Cause A — No data:** The widget has no data for the selected period. See Section 4.

**Cause B — Recharts render error:** Recharts can fail silently if the chart container is zero-width or zero-height. This is mitigated by the `SafeResponsiveContainer` wrapper but may still occur on very narrow viewports or during initial page load.

**Fix for Cause B:**
1. Resize the browser window slightly (triggers a ResizeObserver update).
2. Hard-refresh the page (`Cmd+Shift+R`).
3. Check the browser console for `width(-1) and height(-1)` errors — if present, the container measurement failed. Report to your platform admin.

### 7.2 "Customise" button does not enter edit mode

**Symptom:** Clicking the Customise button (pencil icon) appears to do nothing.

**Diagnosis:** Open the browser console (`Cmd+Option+I`) and look for JavaScript errors. A failed widget import can prevent edit mode from initialising.

**Fix:** Hard-refresh and try again. If the error persists, note the error message and report it.

### 7.3 Widget layout resets to default after saving

**Symptom:** You save a custom layout but on next page load the default template is shown again.

**Cause:** The `PUT /api/v1/metrics/dashboard/preferences` call may be failing silently.

**Diagnosis:**

1. Open the browser DevTools Network tab.
2. Enter edit mode, make a change, click Save Layout.
3. Look for the `preferences` API call — check its status code and response body.

**Common causes:**

| HTTP Status | Cause | Fix |
|-------------|-------|-----|
| 401 | Token expired during the session | Refresh the page to renew the session |
| 422 | Layout JSON is malformed | Remove recently added widgets and try saving again |
| 500 | Backend error | Check `docker compose logs backend --tail=30` |

### 7.4 Period selector change does not update all widgets

**Symptom:** After changing from 30d to 7d, some widgets still show the old time range.

**Cause:** The `PeriodContext` may have failed to propagate. This can happen if a widget component is not subscribed to the context (missing `usePeriod` hook) or has a stale closure.

**Fix:** Hard-refresh the page. If a specific widget consistently does not update, report it as a bug with the widget name.

### 7.5 View tab I created is gone after refresh

**Symptom:** A custom view tab disappears after a page reload.

**Cause:** Custom view tabs are saved server-side via `PUT /api/v1/metrics/dashboard/views`. If the save call failed, the tab was only in client-side state.

**Fix:** Check the DevTools network calls for any failed `views` API requests while you were creating the tab.

---

## 8 · Docker / Infrastructure Issues

### 8.1 `docker compose up` fails with TLS handshake timeout

**Symptom:** During `docker compose up -d --build`, the build stage hangs with `Get "https://registry-1.docker.io/...": context deadline exceeded`.

**Cause:** Docker Hub or an Alpine Linux mirror is temporarily unreachable (DNS or network issue).

**Fix:**

```bash
# Retry the build — network issues are usually transient
docker compose up -d --build backend
# Once backend is up, build frontend separately
docker compose up -d --build frontend
```

If the issue persists, check your machine's DNS resolution and Docker's proxy settings.

### 8.2 `backend` container is `Up` but `/api/health` returns 502

**Symptom:** The backend container is running but requests return 502 Bad Gateway from the nginx proxy.

**Diagnosis:**

```bash
# Check if the backend process is actually listening
docker exec $(docker compose ps -q backend) curl -s localhost:8000/api/health
```

If this returns a response, the issue is in the proxy configuration. If it hangs, the backend process crashed.

**Fix:**

```bash
# Restart backend
docker compose restart backend

# Check logs for startup errors
docker compose logs backend --tail=50
```

### 8.3 Celery Worker keeps restarting

**Symptom:** `docker compose ps` shows `celery-worker` repeatedly restarting.

**Diagnosis:**

```bash
docker compose logs celery-worker --tail=50
```

Look for:

- `ImportError` — a Python import is broken (likely after a code change). Rebuild the backend image:
  ```bash
  docker compose up -d --build celery-worker
  ```
- `AMQP connection refused` — RabbitMQ is not ready yet. The worker should auto-reconnect within 30 seconds; if not: `docker compose restart celery-worker`
- `OperationalError` — database is not accepting connections. Check `docker compose ps postgres`.

### 8.4 `postgres` container is `Up` but queries fail with "role does not exist"

**Symptom:** `psql` commands inside the container fail with `role "platform" does not exist`.

**Cause:** The database was initialised without the `platform` role (e.g. volume was wiped and recreated manually).

**Fix:**

```bash
docker compose down -v  # WARNING: destroys all data
docker compose up -d
# Wait ~60s for init scripts to run
docker compose logs postgres --tail=30
```

---

## 9 · Known Limitations

| Limitation | Notes |
|------------|-------|
| **No real-time streaming** | Dashboard data is polled, not pushed. Minimum refresh is 15 seconds. |
| **MetricsSnapshot latency** | Snapshot-backed widgets (Spend Trend, Defect Rate, etc.) can lag up to 6 hours behind live data. Use `no_cache=true` on the REST API for immediate reads. |
| **Single-org view** | The dashboard always shows one organisation at a time. Multi-org comparison requires separate logins. |
| **No CSV/PDF export** | Data export is not available in the UI. Use the REST API at `GET /api/v1/metrics/engineering`. |
| **Lead Time requires PR webhooks** | Lead Time and PR Lifecycle metrics require GitHub or Azure DevOps webhooks to be configured. IDE hook data alone is not sufficient. |
| **Cost estimates are approximations** | The platform computes cost from token counts using a static pricing table. Actual provider costs will differ. |
| **LLM enrichment delay** | AI-classified intent, complexity, and work category fields are enriched asynchronously (1–5 min after the hook event fires). |
| **Context window size not always populated** | `context_window_size` depends on the extension reporting it; older extension versions leave it null. |

---

## 10 · Where to Get Help

### Log locations

| Service | How to access |
|---------|-------------|
| Backend API | `docker compose logs backend --tail=100` |
| Celery Worker | `docker compose logs celery-worker --tail=100` |
| Celery Beat | `docker compose logs celery-beat --tail=100` |
| MCP Gateway | `docker compose logs mcp-gateway --tail=100` |
| Frontend (nginx) | `docker compose logs frontend --tail=100` |
| Proxy (nginx) | `docker compose logs proxy --tail=100` |

### Useful one-liners

```bash
# All unhealthy / restarting containers
docker compose ps | grep -v "Up (healthy)"

# Recent backend errors (Python tracebacks)
docker compose logs backend --tail=200 | grep -A5 "ERROR\|Exception\|Traceback"

# Last 10 agent_traces inserted
docker exec -i $(docker compose ps -q postgres) psql -U platform platform -c \
  "SELECT id, user_id, model_id, created_at FROM agent_traces ORDER BY created_at DESC LIMIT 10;"

# Check Redis cache size
docker exec $(docker compose ps -q redis) redis-cli DBSIZE

# Verify Celery beat schedule
docker exec -it $(docker compose ps -q celery-beat) \
  celery -A celery_app inspect scheduled
```

### Related documentation

| Document | Use |
|----------|-----|
| [overview.md](./overview.md) | Architecture and feature summary |
| [user-guide.md](./user-guide.md) | Dashboard usage for end users |
| [developer-guide.md](./developer-guide.md) | Backend data models and services |
| [sanity-validation-guide.md](./sanity-validation-guide.md) | Step-by-step E2E validation checklist |
| [sanity-report-2026-05-18.md](./sanity-report-2026-05-18.md) | Initial QA findings and applied fixes |
