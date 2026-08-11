---
title: Background Tasks
tags: [celery, task, queue, worker, beat, chaining, retry, rabbitmq, redis, async]
---

# Background Tasks

Background tasks handle asynchronous processing — webhooks, notifications, governance trace flushing, credential maintenance, PR analysis — without blocking the API. The platform uses Celery with RabbitMQ as the broker and Redis as the result backend.

Many platform operations are too slow or too high-volume to run synchronously: webhook processing may involve multiple external API calls, flushing thousands of governance traces per minute would overload the DB if done inline, and PR analysis pipelines run multi-step LLM evaluations taking 30–120 seconds.

## Queue Priority Ladder

| Queue | Priority | Routed Tasks |
|-------|----------|--------------|
| `critical` | 9 | Emergency operations |
| `governance` | 8 | Governance evaluation, trace flushing |
| `webhooks` | 7 | Incoming webhook processing |
| `analysis` | 5 | PR analysis, AI agent tasks |
| `default` | 3 | Plugin tasks, integration sync |
| `notifications` | 2 | Slack messages, alerts |
| `cleanup` | 1 | Credential maintenance, expired token cleanup |

---

!!! important "Observability compatibility"
    All new Celery tasks get **context propagation for free** (request ID, session ID, user ID, org ID are forwarded via task headers). You do not need to add any observability code to a standard task.

    For AI agent tasks, wrap the entrypoint with `@traced_agent` and call `record_llm_usage()` — see the [Observability Developer Guide](../../development/observability.md) for a full example.

    **Always** use `worker_process_init` (not `worker_init`) for any per-worker initialisation, and register new task modules in the `include` list in `celery_app.py`.

## Task Modules

| Module | Location | Purpose |
|--------|----------|---------|
| `notification_tasks` | `backend/tasks/notification_tasks.py` | Send Slack messages, emails, test payloads |
| `webhook_tasks` | `backend/tasks/webhook_tasks.py` | Process incoming webhooks (GitHub, Slack, Jira, Azure DevOps) |
| `integration_tasks` | `backend/tasks/integration_tasks.py` | Integration sync, health checks |
| `governance_tasks` | `backend/tasks/governance_tasks.py` | Trace flushing, analytics aggregation |
| `credential_tasks` | `backend/tasks/credential_tasks.py` | Plugin credential refresh and validation |
| `pr_analysis_tasks` | `backend/tasks/pr_analysis_tasks.py` | PR analysis pipeline, baseline analysis |
| `chainable_task` | `backend/tasks/chainable_task.py` | `ChainableTask` base class for kwargs-driven chaining |

---

## Adding a New Task

### 1. Create the task function

```python
# backend/tasks/my_tasks.py
from celery_app import celery

@celery.task(bind=True, max_retries=3, default_retry_delay=60)
def my_background_task(self, org_id: int, data: dict):
    try:
        # ... do work ...
        return {"ok": True, "result": "..."}
    except Exception as exc:
        self.retry(exc=exc)
```

### 2. Dispatch the task

```python
from tasks.my_tasks import my_background_task

# Async dispatch (uses TASK_ROUTES queue, falls back to "default")
my_background_task.delay(org_id, {"key": "value"})

# With explicit queue and delay
my_background_task.apply_async(
    args=[org_id, data],
    queue="governance",   # see tasks/queues.py
    countdown=10,         # delay 10 seconds
)
```

### 3. Register for discovery

Ensure the module is imported in `backend/tasks/__init__.py` or included in Celery's autodiscovery list in `celery_app.py`.

---

## Task Chaining (`ChainableTask`)

Any task can participate in kwargs-driven chains by using `base=ChainableTask`:

```python
from tasks.chainable_task import ChainableTask

@celery.task(name="tasks.my_tasks.step_one", base=ChainableTask)
def step_one(x):
    return {"ok": True, "value": x * 2}
```

### Reserved Kwargs

| Kwarg | Type | Purpose |
|-------|------|---------|
| `chain_next` | str | Task name to enqueue after this one |
| `chain_if_key` | str | Only chain when `result[key]` is truthy |
| `chain_kwargs` | dict | Extra kwargs forwarded to the next task |
| `chain_context` | dict | Loop-prevention state (auto-managed) |
| `chain_max_depth` | int | Max hops (default 4) |
| `chain_allow_loop` | bool | Bypass depth guard (avoid unless needed) |

### How Chaining Works

1. `ChainableTask.__call__` pops all `chain_*` kwargs before calling `self.run()`
2. If `chain_next` is absent → no-op
3. If `chain_if_key` is set → chains only when `result[key]` is truthy
4. Depth check: stops if `chain_depth >= chain_max_depth`
5. The task's return dict is merged into `chain_kwargs` (explicit keys win)
6. Updated `chain_context` (depth+1) is forwarded

### Example: PR Analysis → Baseline → Re-run

```python
run_pr_analysis_pipeline.delay(
    org_id=1, repo_full_name="org/repo", pr_number=42,
    chain_next="tasks.pr_analysis_tasks.run_baseline_analysis",
    chain_if_key="deferred",    # only when no baseline exists
    chain_kwargs={
        "org_id": 1,
        "job_id": "auto_baseline_pr_42",
        "chain_next": "tasks.pr_analysis_tasks.run_pr_analysis_pipeline",
        "chain_if_key": "ok",
        "chain_kwargs": {"org_id": 1, "repo_full_name": "org/repo", "pr_number": 42},
    },
)
```

### Best Practices

- Use `chain_if_key` to gate chaining on the result — avoid unconditional chains that can loop
- Keep `chain_max_depth` ≤ 4 for most workflows
- Use result-merge only for values computed inside the task; keep other kwargs explicit
- Do not use `chain_allow_loop=True` without a termination condition

---

## Queue Routing

Queues and priorities are defined in `tasks/queues.py`:

| Queue | Priority | Routed Tasks |
|-------|----------|--------------|
| `critical` | 9 | Emergency operations |
| `governance` | 8 | `tasks.governance_tasks.*` |
| `webhooks` | 7 | `tasks.webhook_tasks.*` |
| `analysis` | 5 | `tasks.agent_tasks.*` |
| `default` | 3 | `tasks.plugin_tasks.*`, `tasks.integration_tasks.*` |
| `notifications` | 2 | `tasks.notification_tasks.*` |
| `cleanup` | 1 | Credential maintenance, cleanup |

---

## Worker Pools

Three worker pools are defined in `tasks/worker_config.py`:

| Pool | Queues | Min Workers | Max Workers | CPU % |
|------|--------|-------------|-------------|-------|
| `critical` | critical, governance | 2 | 8 | 30% |
| `default` | webhooks, analysis, default | 2 | 12 | 50% |
| `background` | notifications, cleanup | 1 | 4 | 20% |

Each pool auto-scales based on available CPUs. Generate the Celery command for a pool:

```python
from tasks.worker_config import get_docker_compose_worker_command
print(get_docker_compose_worker_command("critical"))
# celery -A tasks.celery_app worker --queues=critical,governance --autoscale=2,2 ...
```

---

## Celery Beat Schedule

Periodic tasks run by Celery Beat:

| Task | Schedule | Purpose |
|------|----------|---------|
| Flush governance traces | Every 60s | Batch-write Redis trace buffer to PostgreSQL |
| Clean expired IDE tokens | Every 5min | Remove consumed/expired nonce tokens |
| Aggregate telemetry | Every 15min | Roll up real-time counters into analytics |
| Check integration health | Every 10min | Verify connected integrations are reachable |
| `maintain_plugin_credentials` | Every 5min | Proactive credential refresh/validation for all plugins |

---

## Broker Configuration

| Setting | Value |
|---------|-------|
| Broker | `amqp://{user}:{pass}@rabbitmq:5672/{vhost}` |
| Result backend | `redis://redis:6379/0` |
| Consumer timeout | 3,600,000 ms (1 hour) |
| Heartbeat | 300 seconds |

---

## Monitoring

- **RabbitMQ Management UI**: `http://localhost:15672` (credentials: `ct_user` / `ct_pass`)
  - View queue depths, message rates, consumer counts
- **Celery inspect** (from inside worker container):
  ```bash
  docker compose exec celery-worker celery -A celery_app.celery inspect ping
  docker compose exec celery-worker celery -A celery_app.celery inspect active
  ```

---

## See Also

- [Background Tasks Overview](overview.md)
- [Platform Architecture — Celery services](../../platform/architecture.md)
- [Operations Troubleshooting — Celery issues](../../operations/troubleshooting.md)
