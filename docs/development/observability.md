---
title: Observability Developer Guide
tags: [observability, tracing, sentry, posthog, otel, celery, ai, development, guidelines]
---

# Observability Developer Guide

!!! info "Scope"
    This page covers **how to add observability to code** (developer guide): trace context, Sentry spans, PostHog events, AI usage recording.
    For **verifying and debugging observability in a running deployment**, see the [Observability Runbook](../operations/observability-runbook.md).

Every piece of new code — a new API route, Celery task, AI agent, or frontend feature — must slot into the unified observability stack without any manual wiring. This page is the single source of truth for how to do that correctly.

!!! tip "TL;DR"
    - APIs: nothing extra — `ObservabilityMiddleware` handles it automatically.
    - Celery tasks: nothing extra — `setup_celery_observability` handles it.
    - AI agents: add `@traced_agent("name")` and call `record_llm_usage()` after each LLM call.
    - PostHog: call `track_event()` only for business transitions.
    - Frontend: use `X-Session-ID` + let Sentry auto-inject trace headers.

---

## Identifier Taxonomy

Every span, log line, Sentry event, and PostHog event carries the following tags whenever the information is known. **Do not invent new identifiers — use these.**

| Identifier | Scope | Where it comes from |
|---|---|---|
| `trace_id` | One logical operation end-to-end | OTel SDK (W3C `traceparent` header) |
| `ct.request_id` | One HTTP request | `ObservabilityMiddleware` (auto) |
| `ct.session_id` | One browser tab/session | Frontend `sessionStorage` → `X-Session-ID` header |
| `ct.workflow_id` | One multi-step AI agent run | `@traced_agent` / `AIWorkflowTracker` |
| `user.id` / `user.email` | Authenticated principal | JWT decoded in middleware (best-effort) |
| `ct.org_id` | Organisation of the actor | JWT decoded in middleware (best-effort) |

---

## Backend: New API Routes

`ObservabilityMiddleware` is registered as the **outermost** ASGI middleware in `backend/api/app.py`. It runs before any route handler and automatically:

- Extracts the incoming W3C `traceparent` and starts an OTEL server span.
- Reads `X-Request-ID` / `X-Session-ID` headers (or mints a new request ID).
- Best-effort decodes the JWT for `user_id`, `user_email`, `org_id`.
- Applies all five tags to the current Sentry scope and the OTEL span.
- Echoes `x-request-id` and `x-trace-id` in the response headers.

**You do not need to do anything in a new route to get basic observability.** However, there are three things to keep in mind:

### 1. Use `get_context_dict()` to access identifiers

If your route handler needs to log or forward the current correlation IDs, import from `observability.context`:

```python
from observability.context import get_context_dict

@router.get("/example")
async def example_handler():
    ctx = get_context_dict()
    # ctx contains: request_id, session_id, user_id, user_email, org_id, workflow_id
    logger.info("handling request", extra=ctx)
    ...
```

### 2. Track only business events in PostHog

Do **not** call `track_event()` for every request. PostHog is for product analytics — use it only at meaningful business transitions:

```python
from observability.posthog import track_event

# ✅ CORRECT — a meaningful transition
track_event("user.signup", {"plan": "free"})
track_event("org.created", {"org_id": str(org.id)})
track_event("workflow.started", {"workflow_type": "policy_check"})

# ❌ WRONG — technical noise; use OTEL spans for this
track_event("api.request", {"path": "/v1/projects"})
```

The `track_event` function automatically pulls `user_id`, `session_id`, and `org_id` from context — you only need to pass business-specific properties.

### 3. Capture exceptions with context

For non-unhandled exceptions you want to report manually:

```python
from observability.sentry import capture_exception_with_context

try:
    ...
except SomeExpectedError as exc:
    capture_exception_with_context(exc, extra={"resource_id": resource_id})
    raise
```

---

## Backend: New Celery Tasks

Context propagation across Celery tasks is handled automatically by `setup_celery_observability()` in `backend/observability/celery_integration.py`. It:

- Serialises the current context (`request_id`, `session_id`, `user_id`, `org_id`, `workflow_id`) into the task's `headers` dict via `before_task_publish`.
- Injects the W3C `traceparent` header so the OTEL collector links the task span as a child of the originating HTTP span.
- Restores the context inside the worker process via `task_prerun`.

**You do not need to do anything in a new task.** The context flows automatically. However, there are two things to keep in mind:

### 1. Use `worker_process_init` for per-worker init, not `worker_init`

If your task module needs any per-worker initialization (e.g., a connection pool, a registry), attach it to `worker_process_init` — not `worker_init` — so it runs in every forked child:

```python
from celery import signals

@signals.worker_process_init.connect
def _init_my_pool(**kwargs):
    MyPool.connect()
```

Using `worker_init` runs only in the parent process. Autoscaled workers spawned later will miss it entirely.

### 2. Register new task modules in `celery_app.py`

Add your module to the `include` list in `backend/celery_app.py`:

```python
celery = Celery(
    "ct_tasks",
    broker=RABBITMQ_URL,
    backend=REDIS_URL,
    include=[
        ...
        "tasks.your_new_tasks",   # add here
    ],
)
```

---

## Backend: New AI Agents

Every AI agent entrypoint must be wrapped with the `@traced_agent` decorator. This creates an OTEL span that carries all correlation IDs and links the agent run to the HTTP request that triggered it.

### Using `@traced_agent`

```python
# backend/your_module/your_agent.py
from observability.ai_decorators import traced_agent, record_llm_usage

@traced_agent("my_agent_name")
async def run_my_agent(*, workflow_id: str | None = None, **kwargs):
    # workflow_id is injected by the decorator if not provided
    ...
    response = await anthropic_client.messages.create(...)
    record_llm_usage(response, prompt=prompt_text, response_text=response.content[0].text)
    return result
```

`record_llm_usage` sets the following attributes on the current span:

| Attribute | Source |
|---|---|
| `llm.model` | `response.model` |
| `llm.input_tokens` | `response.usage.input_tokens` |
| `llm.output_tokens` | `response.usage.output_tokens` |
| `ai.prompt` | Full text (only when `AI_CAPTURE_CONTENT=true`) |
| `ai.prompt.sha256` | SHA-256 hash (when `AI_CAPTURE_CONTENT=false`) |
| `ai.prompt.tokens` | Approximate token count from word split |
| `ai.response` | Full text (only when `AI_CAPTURE_CONTENT=true`) |

### Using `AIWorkflowTracker` (alternative for multi-step workflows)

For longer workflows with multiple intermediate steps, use `AIWorkflowTracker` as a context manager. It emits PostHog `workflow.started` / `workflow.completed` / `workflow.failed` events automatically:

```python
from observability.ai_observability import AIWorkflowTracker

async def run_analysis(job_id: str):
    with AIWorkflowTracker("analysis_workflow", job_id=job_id, model="claude-opus-4") as tracker:
        result = await step_one()
        tracker.record_tokens(input_tokens=500, output_tokens=200, cost_usd=0.005)
        result2 = await step_two(result)
        tracker.record_tokens(input_tokens=300, output_tokens=150, cost_usd=0.003)
    return result2
```

### Prompt capture policy

| Environment | `AI_CAPTURE_CONTENT` | What is captured |
|---|---|---|
| Production | `false` (default) | SHA-256 hash + approximate token count only |
| Dev / staging | `true` | Full prompt and response text (first 8 000 chars) |

**Never set `AI_CAPTURE_CONTENT=true` in production** — customer code runs through these prompts.

### LangGraph / LangChain agents

Wrap the top-level entrypoint (the function that starts the graph) with `@traced_agent`. Do not wrap individual nodes — the decorator creates one parent span per workflow run, and node-level spans can be added manually inside nodes with `trace.get_tracer("ct.ai").start_as_current_span(...)` if needed.

---

## Backend: New Database Migrations

If a feature adds a new table, the migration must follow the existing convention in `backend/alembic/versions/`. Name the file `NNN_description.py` where `NNN` is the next sequence number:

```
014_baseline_analysis_runs.py
015_daily_reports.py        ← added by observability plan
016_your_new_table.py       ← yours goes here
```

Set `down_revision` to the previous file's revision ID.

---

## Frontend: New Pages and Flows

### Session ID propagation

Every Axios request automatically includes `X-Session-ID` (set up in `frontend/src/services/api.js`). **Do not add it again** in individual page components or services.

### Sentry trace headers

Sentry v8's `browserTracingIntegration` automatically injects `sentry-trace` and `baggage` headers for any outbound request whose origin matches `tracePropagationTargets`. This is configured globally in `frontend/src/main.jsx` — the API hostname is derived at runtime from `VITE_API_BASE_URL` (the same variable used for all proxy/domain routing), so no separate `VITE_API_PUBLIC_HOST` is needed. You do not need to add headers manually or set an extra env var.

### PostHog identify on auth state changes

`posthog.identify()` and `posthog.group()` are called from `frontend/src/auth/AuthContext.jsx` at login, session restore, and logout. **Do not call them anywhere else.** If a new auth flow is added (e.g. SSO magic link), update `AuthContext.jsx` to call `posthog.identify(userId, { email, org_id })` there.

### Capturing custom frontend events

Use the PostHog global only for meaningful user interactions. Import the lazy-loaded client:

```javascript
// The posthog-js client is lazy-loaded in main.jsx — access it via window.posthog
// or import posthog-js directly in the component:
import posthog from "posthog-js";

// ✅ Meaningful business event
posthog.capture("analysis.started", { project_id: projectId });

// ❌ Technical noise — don't do this
posthog.capture("button.clicked", { button: "submit" });
```

Always pass the `$session_id` property so the event joins the browser session:

```javascript
const sessionId = sessionStorage.getItem("ct_session_id");
posthog.capture("workflow.completed", {
    workflow_id: workflowId,
    $session_id: sessionId,
});
```

---

## Span and Tag Naming Conventions

All custom span and tag names use the `ct.` prefix to distinguish CognitivTrust-specific attributes from standard OTel semantic conventions.

| Prefix | Use for | Example |
|---|---|---|
| `ct.*` | Business identifiers | `ct.request_id`, `ct.org_id`, `ct.workflow_id` |
| `llm.*` | LLM call metrics | `llm.model`, `llm.input_tokens`, `llm.output_tokens` |
| `ai.*` | AI content (opt-in) | `ai.prompt`, `ai.response`, `ai.prompt.sha256` |
| `ct.agent.*` | Agent lifecycle | `ct.agent.name`, `ct.agent.status` |
| OTel semantic | HTTP / DB standard | `http.method`, `db.statement`, `http.status_code` |

Do not prefix tags with arbitrary module names (e.g. `governance.trace_id`). Reuse the standard set.

---

## Logging

Use `structlog` or the standard `logging` module. Structured JSON is the default format in production (`LOG_FORMAT=json`). The correlation IDs are not automatically injected into log records — if you need them in logs, add them explicitly:

```python
import logging
from observability.context import get_context_dict

logger = logging.getLogger(__name__)

ctx = get_context_dict()
logger.info("Processing request", extra={"ct_request_id": ctx.get("request_id"), "ct_org_id": ctx.get("org_id")})
```

For Celery tasks, the context is restored before `task_prerun` fires, so you can safely call `get_context_dict()` at the start of the task body.

---

## Environment Variables Checklist for New Features

When adding a new feature, check whether it needs any new env vars. If so:

1. Add the field to `backend/core/config.py` as a `Settings` dataclass field with a sane default.
2. Add the variable to `.env.example` with a comment explaining what it controls.
3. Document it in `docs/development/environment-variables.md` in the appropriate section.

For observability-specific vars, see the [Environment Variables reference — Observability section](environment-variables.md#observability-debug) (Sentry, PostHog, OpenTelemetry, AI, and Daily Digest subsections).

---

## Switching Observability Backends

The platform supports two backends controlled by `OBSERVABILITY_BACKEND`:

| Value | Traces go to | When to use |
|---|---|---|
| `otel` | Self-hosted OTEL collector (stdout/debug) | Default — all environments while Logfire is down |
| `logfire` | Pydantic Logfire cloud | After Logfire re-integration plan executes |

**The switch is purely config.** No application code changes are needed to flip between backends. Existing `_setup_logfire()` and `import logfire` statements are already in the codebase and wake up automatically when `OBSERVABILITY_BACKEND=logfire`.

See the [Observability Runbook](../operations/observability-runbook.md) for the step-by-step flip procedure and the verification checklist.

---

## Daily Digest Reporting

The platform sends a daily email digest at 08:00 UTC (configurable via `DAILY_DIGEST_TZ`) consolidating errors, sessions, signups, and cross-tool correlations. This is handled by:

```
backend/reporting/
  daily_digest.py        # orchestrator (Celery task)
  sources/
    sentry_source.py     # Sentry Issues + Events API
    posthog_source.py    # PostHog HogQL Query API
    db_source.py         # platform DB (users, orgs)
    logfire_source.py    # stub — "Logfire pending" until re-integration plan
  correlator.py          # joins Sentry issues ↔ PostHog sessions on ct.session_id
  email.py               # renders templates and dispatches via shared SMTP
  storage.py             # persists rendered HTML to volumes/ or S3
  templates/
    daily_digest.html.j2
    daily_digest.txt.j2
```

### Adding a new data source to the digest

1. Create `backend/reporting/sources/your_source.py` returning a typed dataclass.
2. Import and call it in `daily_digest.py` alongside the existing sources.
3. Add a section to both Jinja2 templates (HTML and TXT).
4. The correlator receives the new data and can use it for cross-linking.

### Manual trigger

```bash
# Via internal API (requires CTAdmin role)
curl -X POST http://localhost/api/v1/internal/reports/daily-digest \
  -H "Authorization: Bearer <admin-token>"

# With a specific date
curl -X POST http://localhost/api/v1/internal/reports/daily-digest \
  -H "Authorization: Bearer <admin-token>" \
  -H "Content-Type: application/json" \
  -d '{"report_date": "2026-04-19"}'
```

---

## Compatibility Checklist

Before opening a PR for any new API, task, or AI agent, verify:

- [ ] No new identifiers invented — existing `ct.*` taxonomy used.
- [ ] New AI agents wrapped with `@traced_agent("descriptive_name")`.
- [ ] `record_llm_usage()` called after every LLM response.
- [ ] `track_event()` called only at genuine business transitions (not every API call).
- [ ] New task module added to `celery_app.py` `include` list.
- [ ] Worker init uses `worker_process_init`, not `worker_init`.
- [ ] New env vars added to `config.py`, `.env.example`, and `docs/development/environment-variables.md`.
- [ ] New DB tables have a numbered Alembic migration.
- [ ] Frontend Axios requests do not manually add `sentry-trace`, `traceparent`, or duplicate `X-Session-ID`.
- [ ] PostHog `identify` / `group` changes go through `AuthContext.jsx` only.

---

## See Also

- [Observability Runbook](../operations/observability-runbook.md) — OTLP path verification, smoke tests, daily digest verification checklist
- [Environment Variables](environment-variables.md) — full reference for all observability env vars
- [Background Tasks Developer Guide](../features/background-tasks/developer-guide.md) — Celery queues, task chaining, retry patterns
- [Security Developer Guide](../features/security/developer-guide.md) — PII handling, `SENTRY_SEND_PII`, prompt capture policy
