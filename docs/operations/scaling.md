---
title: Scaling Guide
tags: [scaling, postgresql, redis, rabbitmq, celery, fastapi, capacity]
---

# Scaling Guide

## Current Capacity Estimates

| Component | Default Config | Estimated Throughput |
|-----------|---------------|---------------------|
| PostgreSQL | pool_size=20, max_overflow=30 | ~50 concurrent connections → 200–500 req/s |
| Redis | Single node | ~10k ops/s |
| RabbitMQ | Single node | ~5k msg/s |
| Celery Workers | 3 pools × 2–12 workers | ~50–200 tasks/min |
| Backend (FastAPI) | 1 Uvicorn process | ~500 req/s (I/O-bound) |

---

## Scaling Each Component

### PostgreSQL

1. **PgBouncer**: Add a connection pooler between the API and Postgres for connection multiplexing — recommended above 100 concurrent connections.
2. **Read replicas**: Route read-heavy queries (`GET /governance/traces`, dashboard queries) to a read replica.
3. **Table partitioning**: Partition `agent_traces` by `created_at` (monthly) when the table exceeds ~10M rows.
4. **Indexing**: Monitor `pg_stat_user_indexes` for unused indexes and `pg_stat_statements` for slow queries.

### Redis

1. **Redis Sentinel**: 3-node Sentinel for automatic failover.
2. **Redis Cluster**: For >16 GB data or >50k ops/s, shard across a Redis Cluster.
3. **Memory limits**: Set `maxmemory` and `maxmemory-policy allkeys-lru`.
4. **TLS**: Enable TLS in production for encrypted communication.

### RabbitMQ

1. **Mirrored queues**: Enable `ha-mode: all` for queue durability across nodes.
2. **Shovel plugin**: For cross-datacenter replication.
3. **Lazy queues**: Enable for `cleanup` and `notifications` queues to reduce memory pressure.

### Celery Workers

Worker pools auto-scale based on CPU:

| Pool | Queues | Min | Max | CPU % |
|------|--------|-----|-----|-------|
| critical | critical, governance | 2 | 8 | 30% |
| default | webhooks, analysis, default | 2 | 12 | 50% |
| background | notifications, cleanup | 1 | 4 | 20% |

To scale: increase `resource_pct` in `tasks/worker_config.py` or run additional Celery worker containers.

### Backend API (FastAPI)

**Current state**: Single Uvicorn process. Adequate for low-to-medium traffic.

**Horizontal scaling options**:

1. **Multiple workers**: Set `WEB_CONCURRENCY=2` (or higher) in `.env` to enable multiple Uvicorn workers. No sticky sessions needed — JWT is stateless.
2. **Gunicorn**: Use `gunicorn -k uvicorn.workers.UvicornWorker -w 4` for multi-process.
3. **Kubernetes**: Use HPA targeting 70% CPU utilization.

### Document Processing

**Current state**: `POST /v1/organizations/{org_id}/process-documents` runs inline with a 600-second timeout — blocks a Uvicorn worker for the full duration.

**Planned**: Move to a Celery task (Phase 3b). The endpoint will return `202 Accepted` with a task ID; a polling endpoint will report progress.

---

## Monitoring Thresholds

| Metric | Alert Threshold |
|--------|----------------|
| DB connection pool exhaustion | >80% utilization |
| Redis memory usage | >80% maxmemory |
| Celery queue depth | >1000 tasks pending |
| API response time (p95) | >500 ms |
| Governance task execution (p95) | >30 s |

---

## See Also

- [Platform Architecture](../platform/architecture.md)
- [Deployment Guide](deployment.md)
- [Background Tasks](../features/background-tasks/overview.md)
