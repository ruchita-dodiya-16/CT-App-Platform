# Context Brain V1 — Operational Runbook

> **Companion docs:**
> - `brain/USER_TESTING.md` — operator / curl-tester / browser / Cursor flows
> - `brain/INTEGRATIONS.md` — what's wired, by which flag, and what's still a gap

## 0. TL;DR

```bash
# Start everything (existing platform + Brain overlay) and apply the
# one-time schema/topics/migrations:
make brain-up-init

# 11-check end-to-end smoke (auth → REST → seed → query → verify → RBAC):
make brain-smoke

# Print a fresh dev JWT for org_id=1:
JWT=$(make brain-jwt)

# Seed the demo Change chg_8a2f again at any time:
make brain-seed
```

If you'd rather drive the stack by hand:

```bash
docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml up -d
bash brain/tools/init_stack.sh        # idempotent bootstrap
bash brain/tools/smoke.sh             # end-to-end verification

curl http://localhost:18080/health    # brain-api  (PUBLIC_PORT)
curl http://localhost:18081/health    # brain-assembler

# View the demo timeline:
curl -H "Authorization: Bearer $JWT" \
     http://localhost:18080/v1/changes/chg_8a2f/timeline | jq
```

## 1. Bring-up

1. Copy `brain/.env.brain.example` → `.env.brain`, fill secrets (Anthropic, Voyage, Postgres pw).
2. Source it: `set -a; source .env.brain; set +a`.
3. Bring up:

   ```bash
   docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml up -d
   ```

4. Tail logs by service: `docker compose logs -f brain-api brain-assembler brain-extractor-realtime`.
5. Apply Postgres migrations (idempotent):

   ```bash
   docker compose exec postgres-brain psql -U brain -d brain \
       -f /docker-entrypoint-initdb.d/0001_init.sql
   docker compose exec postgres-brain psql -U brain -d brain \
       -f /docker-entrypoint-initdb.d/0002_learning.sql
   ```

6. Apply Neo4j init + materialized views:

   ```bash
   docker compose exec neo4j cypher-shell -u neo4j -p $NEO4J_PASSWORD \
       -f /var/lib/neo4j/import/init.cypher
   docker compose exec neo4j cypher-shell -u neo4j -p $NEO4J_PASSWORD \
       -f /var/lib/neo4j/import/materialized_views.cypher
   ```

7. Create Redpanda topics (idempotent, see `brain/infra/redpanda/topics.yaml`).
8. Verify MinIO buckets exist (`brain-raw`, `brain-artifacts`, `brain-cache`, `brain-backups`, `brain-eval-fixtures`).

## 2. Feature flags

All flags default **off**. Flip them in your environment to enable Brain in a given layer.

| Flag                      | Behaviour when on                                                             |
| ------------------------- | ----------------------------------------------------------------------------- |
| `BRAIN_ENABLED`           | Master switch. Required for every other flag.                                 |
| `BRAIN_PR_ANALYSIS`       | PR Analysis pipeline asks Brain for `pr_review` bundle.                       |
| `BRAIN_IDE_GUIDANCE`      | `analyze_payload` augments AgentIntelligence with Brain `ide_guidance`.       |
| `BRAIN_PHASE3`            | Phase 3 baseline-wrapper queries Brain (shadow-mode by default).              |
| `BRAIN_GOVERNANCE`        | governance verdicts fork-emit GovernanceTraceAtoms.                           |
| `BRAIN_SLACK`             | Slack plugin emits raw chat + handles `/ask-brain …`.                         |
| `BRAIN_CHANGE_VIEW`       | Frontend mounts `/brain/changes/*` routes (default true once `BRAIN_ENABLED`).|
| `BRAIN_VERIFY_AGENT`      | governance hits `POST /changes/{id}/verify` for agent actions.                |

Flags are read by `backend/services/brain_bridge/flags.py` and `frontend/src/pages/brain/brainClient.js`.

## 3. Adding a generic external connector

1. Author YAML following `brain/extractors/generic/configs/_examples/{jira,gitlab,sentry,snyk}.yaml`.
2. Validate locally:

   ```bash
   python -m brain.extractors.generic.schema_validator your-config.yaml
   ```

3. Upload via the admin UI: Frontend → `/brain/admin/connectors` → paste YAML → **Dry-run** → review staging-topic emissions.
4. Promote with the **Promote** button (sets `mode=live` in `generic_connector_config`).
5. Webhook URL: `POST https://<host>/v1/brain/ingest/{config_id}`. Polling configs run on Celery beat (default every 15m).

## 4. Recovering from an extractor crash

Symptoms: lag on Redpanda topics, DLQ growing, Prometheus `brain_extractor_dropped_total` ticking.

```bash
# 1. Identify the failing extractor:
docker compose ps | grep extractor
docker compose logs --tail=200 brain-extractor-realtime

# 2. Inspect the DLQ topic for the problem payload:
rpk topic consume <extractor>.dlq --num 5

# 3. Roll the worker (offsets persist):
docker compose restart brain-extractor-realtime

# 4. If a poison pill, manually seek past it:
rpk group seek <consumer-group> --topic <topic> --to <offset+1>

# 5. After fix, replay quarantined events:
python -m brain.extractors._framework.dlq replay --topic raw.git
```

## 5. Rotating credentials

| Secret                    | Where                                          | Rotation steps                                                                 |
| ------------------------- | ---------------------------------------------- | ------------------------------------------------------------------------------ |
| `BRAIN_JWT_SECRET`        | `.env.brain`                                   | Reuse existing platform JWT secret (single-source). Restart all brain-* svcs.  |
| `NEO4J_PASSWORD`          | docker-compose secret                          | `cypher-shell ALTER USER`, update env, restart.                                |
| `BRAIN_PG_DSN` password   | postgres-brain                                 | `ALTER USER brain WITH PASSWORD …`, update env, restart all brain-* services.  |
| `LITELLM_*_API_KEY`       | `brain/infra/litellm/litellm_config.yaml`      | Edit yaml, `docker compose restart litellm-proxy`.                             |
| `VOYAGE_API_KEY`          | embedder env                                   | `docker compose restart brain-embedder`.                                       |
| Slack signing secret      | `SLACK_SIGNING_SECRET`                         | Rotate in Slack admin, update env, restart `backend`.                          |

After rotation: run `python -m brain.tools.audit_chain_verifier` to ensure no audit chain breaks.

## 6. Reranker rollback

Each fine-tune writes a row in `reranker_runs` with `status` ∈ {`pending`, `eval_passed`, `eval_failed`, `promoted`, `rolled_back`}.

```bash
# List recent runs:
docker compose exec postgres-brain psql -U brain -d brain \
    -c "SELECT id, base_model, eval_score, status, promoted_at FROM reranker_runs ORDER BY id DESC LIMIT 10"

# Roll back to the last known-good run:
python -m brain.learning.finetune.reranker_eval --rollback-to <run_id>
docker compose restart brain-assembler   # re-loads the active reranker checkpoint
```

The active checkpoint name is stored in `BRAIN_RERANKER_CHECKPOINT` (env). The
rollback CLI updates this env in the running container and the assembler
hot-reloads it. Validate with:

```bash
curl http://localhost:8001/v1/debug/rerank | jq .checkpoint
```

## 7. On-call quick reference

| Symptom                                    | First check                                                                           |
| ------------------------------------------ | ------------------------------------------------------------------------------------- |
| `/v1/changes/{id}/timeline` slow           | Redis hit-rate dashboard (`brain_cache_hit_total`); confirm change_edge_linker alive. |
| Hallucination rate spikes                  | `brain_eval_hallucination_max_rate`; freeze reranker; run rollback.                   |
| `change_id` coverage <95%                  | `correlation_coverage_report` JSON in `brain/eval/reports/`; check secure_intent path.|
| Audit log gaps                             | Run `audit_chain_verifier`; if break, freeze writes, restore from `brain-backups`.    |
| Extractor lag                              | Section 4 above.                                                                      |
| Cross-tenant 4xx anomalies                 | Check `brain_audit_403_total` per org; ensure JWT org_id mapping intact.              |

## 8. Useful queries

```bash
# Top recent changes by readiness band:
curl "http://localhost:18080/v1/changes?org_id=1&limit=20" | jq '.items[] | {id,readiness}'

# Pre-warm the PR review bundle (called by webhooks but useful manually):
curl -X POST "http://localhost:18080/v1/prewarm/pr/demo-org%2Fdemo-repo%2342" \
    -H "Authorization: Bearer $JWT"

# Verify an agent action:
curl -X POST "http://localhost:18080/v1/changes/chg_8a2f/verify" \
    -H "Authorization: Bearer $JWT" \
    -H "Content-Type: application/json" \
    -d '{"org_id":1,"action":{"kind":"code_edit","summary":"tighten cookies","files":["backend/api/v1/routes/auth.py"]},"explain":true}'
```

## 9. Disaster recovery

* **Neo4j**: nightly export to `s3://…/brain-backups/neo4j/<date>.dump`. Restore: `neo4j-admin database load brain --from-stdin`.
* **postgres-brain**: nightly `pg_dump` → `brain-backups`. Restore: `pg_restore -d brain`.
* **MinIO** raw + artifacts: object-versioning on; restore via `mc cp --version-id`.
* **Redpanda**: dev = ephemeral, prod = 3 brokers + tiered storage.

## 10. Deprecation / freeze procedure

To freeze writes (for backups or major schema migration):

```bash
# Halt extractors:
docker compose stop brain-extractor-realtime brain-extractor-polling brain-extractor-generic
# brain-api stays up read-only; clients see degraded:true on /context.
```

Resume by starting them again — they pick up at last committed offset.
