---
title: Observability Runbook
tags: [observability, otel, sentry, posthog, tracing, debugging, runbook]
---

# Observability Runbook

!!! info "Scope"
    This page covers **verifying and debugging observability** in a running deployment (operations runbook): checking Sentry, PostHog, and trace pipelines.
    For **how to instrument new code** with tracing and AI usage recording, see the [Observability Developer Guide](../development/observability.md).

Cross-tool correlation smoke test and common debugging procedures for the
CognitivTrust unified observability stack.

---

## Identifier Taxonomy

Every span, log line, Sentry event and PostHog event carries all of the
following identifiers when known:

| Identifier | Owner | Header / attribute |
|---|---|---|
| `trace_id` | OTel SDK (W3C) | `traceparent`, span attribute |
| `ct.request_id` | `ObservabilityMiddleware` | `X-Request-ID` req+resp, span attr |
| `ct.session_id` | Frontend (`sessionStorage`) | `X-Session-ID` header, Sentry tag |
| `ct.workflow_id` | `AIWorkflowTracker` | span attr `ct.workflow.id` |
| `user.id` | JWT claim | Sentry `user.id`, span attr |
| `ct.org_id` | JWT claim | Sentry tag, span attr, PostHog group |

---

## Trace Path Verification

There is no separate collector service. Spans go directly to:

| `OBSERVABILITY_BACKEND` | Destination |
|---|---|
| `logfire` (prod default) | Logfire cloud via Logfire SDK (`LOGFIRE_TOKEN` required) |
| `otel` (dev fallback) | Container stdout via `ConsoleSpanExporter` |

### Prerequisites

```bash
# All services running
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d
```

### Step 1 — Confirm spans are being emitted

**Logfire mode:**
Check the Logfire UI at [logfire.pydantic.dev](https://logfire.pydantic.dev). Spans appear within a few seconds.

**OTEL console mode:**
Watch the backend container's stdout for JSON span output:

```bash
docker logs backend -f 2>&1 | grep -E "ct\.|trace_id|user\.id"
```

### Step 2 — Trigger a test request with known identifiers

```bash
SESSION_ID="test-$(date +%s)"
REQUEST_ID=$(uuidgen)

curl -s -o /dev/null -D - http://localhost/api/health \
  -H "X-Session-ID: $SESSION_ID" \
  -H "X-Request-ID: $REQUEST_ID"
```

### Step 3 — Verify response headers

The response must include both `x-request-id` and `x-trace-id`:

```bash
curl -si http://localhost/api/health | grep -i "x-request-id\|x-trace-id"
# Expected output:
# x-request-id: <uuid>
# x-trace-id: <32-hex-chars>
```

### Step 4 — Verify span attributes

**OTEL console mode** — check the backend container logs:

```bash
docker logs backend --since 30s 2>&1 | grep "ct\."
# Expect lines containing:
#   -> ct.request_id: <uuid>
#   -> ct.session_id: <value>  (if X-Session-ID was sent)
```

**Logfire mode** — search the Logfire UI using the `trace_id` from the response header.

### Step 5 — Trigger a 500 and verify Sentry event has ct.trace_id

```bash
# Trigger an error endpoint or a real user action that causes a 500.
# In Sentry, find the event and confirm:
#   - Tags: ct.request_id, ct.session_id, ct.org_id, ct.trace_id
#   - User: id + email present (if authenticated)
# The ct.trace_id value must match the x-trace-id response header from step 3.
```

### Step 6 — Cross-link Sentry ↔ Logfire

1. Copy `ct.trace_id` from the Sentry event tag.
2. In Logfire, search for that trace ID — you should find the full span tree:
   HTTP span → Celery task span → AI agent span.

### Step 7 — Verify Sentry Replay linkage

1. Find the Sentry error event (step 5).
2. Click "Replay" in the Sentry UI.
3. Confirm the replay session ID matches `ct.session_id` in the event tags.

---

## PostHog Identity Verification

After a user logs in from the frontend:

1. Open PostHog → Persons → find the user by email.
2. Confirm `identify` was called — the person should have `email` property set.
3. Check the session recording is linked to the person.
4. Confirm the `organization` group property is present.

---

## Daily Digest Manual Trigger

Trigger yesterday's digest without waiting for the 08:00 UTC schedule:

```bash
# Via the internal API route (requires platform-admin role)
curl -X POST http://localhost/api/v1/internal/reports/daily-digest \
  -H "Authorization: Bearer <admin-token>"

# Specify an explicit date (ISO format):
curl -X POST http://localhost/api/v1/internal/reports/daily-digest \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"report_date": "2026-04-19"}'

# Or directly via Celery
docker compose exec celery-worker \
  celery -A celery_app call tasks.reporting_tasks.daily_digest \
  --args='[]'
```

Check the result:

```bash
# Rendered HTML is saved to volumes/reports/daily/YYYY-MM-DD.html (dev)
ls -la volumes/reports/daily/
```

### Verification Checklist

After a successful manual run, verify the following:

1. **HTML file exists** — `ls volumes/reports/daily/<date>.html` returns the file.
2. **Email received** — check `DAILY_DIGEST_RECIPIENTS` inbox for subject
   `[CognitivTrust] Daily Digest — <date>`.
3. **Both parts present** — the email client shows HTML view (styled table)
   and a plain-text fallback.
4. **Sentry section populated** — "Total errors" and top issues table show
   real numbers (not "—") if Sentry API token is configured.
5. **PostHog section populated** — "Unique users", "Sessions" show real
   numbers; top pages and geo tables render.
6. **AI Workflows section** shows the italic placeholder text:
   *"Logfire integration pending — AI workflow metrics will appear here once enabled."*
7. **Correlations table** shows up to 5 Sentry issues; any issue whose
   `ct.session_id` tag matches a PostHog session has a "Replay" deep-link.
8. **DB record written** — `SELECT * FROM daily_reports WHERE report_date = '<date>';`
   returns one row with non-empty `metrics_json` and `artifact_url`.

---

## Common Issues

### Spans not appearing

**Logfire mode:**
1. Check `OBSERVABILITY_BACKEND=logfire` and `LOGFIRE_TOKEN` are set for the backend container.
2. Confirm the backend can reach Logfire cloud (check for network errors in container logs).
3. Check `docker logs backend --since 60s` for any Logfire SDK warnings.

**OTEL console mode:**
1. Check `OBSERVABILITY_BACKEND=otel` is set for the backend container.
2. Spans print to stdout — run `docker logs backend --since 60s` and look for JSON span output.

### Sentry events missing ct.* tags

1. Confirm `ObservabilityMiddleware` is registered **last** in `app.py`
   (last-added = outermost ASGI middleware).
2. Check the request has a valid `Authorization: Bearer <token>` header —
   JWT is decoded best-effort for the tags; malformed/missing tokens result
   in null user_id/org_id.

### PostHog events missing session linkage

1. Confirm the frontend sends `X-Session-ID` on every Axios request (check
   Network tab DevTools → request headers).
2. Confirm `posthog.identify()` was called after login
   (AuthContext → `setAuth`).

---

## Switching Between Backends

The switch is a single environment variable — no code changes required.

| Environment | `OBSERVABILITY_BACKEND` | `OTEL_EXPORTER_OTLP_ENDPOINT` | Result |
|---|---|---|---|
| Production (default) | `logfire` | — | Spans → Logfire cloud |
| Local dev (default) | `otel` | _(empty)_ | Spans → container stdout |
| Local dev + collector | `otel` | `http://otel-collector:4317` | Spans → local collector |
| Local dev + Logfire | `logfire` | — | Spans → Logfire cloud |

### Use Logfire in dev (no collector needed)

```bash
# .env
OBSERVABILITY_BACKEND=logfire
LOGFIRE_TOKEN=<your-token>
```

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml \
  restart backend celery-worker celery-beat
```

### Run the optional OTEL Collector on demand

The collector is **not** part of any default compose stack. Spin it up
only when you want to inspect raw OTLP spans locally (e.g. debugging
without Logfire, or comparing raw OTEL with Logfire enriched view).

```bash
# 1. Start the collector (joins the existing appnet network)
docker compose -f docker-compose.otel.yml up -d

# 2. Point the backend at it
# .env:
#   OBSERVABILITY_BACKEND=otel
#   OTEL_EXPORTER_OTLP_ENDPOINT=http://otel-collector:4317

# 3. Restart backend services
docker compose -f docker-compose.yml -f docker-compose.dev.yml \
  restart backend celery-worker celery-beat

# 4. Watch spans
docker logs otel-collector -f

# 5. Stop collector when done
docker compose -f docker-compose.otel.yml down
# Restore .env, restart backend again
```

Optional — set `LOGFIRE_TOKEN` in `.env` while the collector is running to
also mirror spans to Logfire cloud simultaneously.

---

## Brain / PRS metrics (brain-api)

When the Brain overlay is deployed, scrape or inspect Prometheus metrics from `brain-api` (port depends on compose mapping, often `18080`).

| Metric | Use |
|--------|-----|
| `api_prs_read_change_total` | Change readiness read volume |
| `api_prs_read_project_total` | Project rollup reads |
| `brain_prs_explainer_run_total` | Explainer invocations |
| `brain_prs_explainer_fallback_total` | Deterministic fallback (LLM off or degraded) |
| `readiness_band_total` | Band distribution by org |
| `readiness_compute_seconds` | Scorer latency |
| `prs_v1_deprecated_calls_total` | v1 shim usage (migration tracking) |

High fallback rate with `PRS_LLM_EXPLAIN_ENABLED=true` usually means provider timeout or redactor errors — check `brain_prs_explainer_redactor_errors_total` if exposed.

See [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md#observability).
