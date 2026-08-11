# Context Brain V1 — Architecture

The 9-layer + 5-invariant spec. Reads in 5 minutes; commits us for life.

## The 5 Invariants (encoded in code, tested in CI)

| # | Invariant                          | Enforcement                                                                                                              |
|---|------------------------------------|---------------------------------------------------------------------------------------------------------------------------|
| 1 | Atoms immutable; only supersession | `BaseAtom` is `frozen`; updates use `bitemporal.supersede()`. Brain API rejects PUT/PATCH on atoms.                       |
| 2 | All writes through Redpanda        | Extractors are the ONLY services with Neo4j write credentials. Brain API publishes to bus on POST.                        |
| 3 | All reads through Brain API        | Neo4j credentials live only in `brain-api` and `brain-assembler`. Frontend / SDK / MCP / Slack / IDE all hit Brain API.   |
| 4 | Multi-tenant by `org_id`           | Every Cypher query includes `WHERE n.org_id = $org_id`. RBAC decorator validates the JWT claim and rejects mismatch.     |
| 5 | No service talks to an LLM directly | Only `litellm-proxy` holds provider keys. `LITELLM_BASE_URL` is the only LLM endpoint anywhere.                          |

## The 9 Layers (top to bottom)

```
L9  Distribution     ────  Brain MCP (TS) | Python SDK | Frontend pages | Slack /ask-brain
L8  Governance       ────  PII gate | RBAC | Merkle audit chain
L7  Quality + Learning ──  Promptfoo | Langfuse | Continuous Learning (calibration, decay, finetune)
L6  Brain API        ────  FastAPI: /atoms /query /context /changes /decisions /agent-actions /verify
L5  Context Assembler ───  9-step pipeline; 7 strategies (pr_review / ide_guidance / phase3_drift /
                            governance / slack_qa / change_view / agent_verify); cache + rerank + budget
L4  Linkers          ────  ast / threat / decision / intel_overlay / change_edge / similarity /
                            ownership / policy_match / readiness_scorer
L3  Storage          ────  Neo4j 5 (graph) | postgres-brain + pgvector (embeddings, audit, feedback)
                            | MinIO (raw artifacts) | Redis (hot-path cache)
L2  Extractors       ────  24 adapters on BaseExtractor framework (4 core + change_correlator +
                            12 external feeds + 3 plugin extensions + generic + verification)
L1  Ingestion        ────  Redpanda topics: raw.* and atoms.*
```

## Hot path — one webhook end-to-end

1. GitHub PR-open hits `/v1/webhooks/github` on the existing backend.
2. Backend persists as today AND fork-emits to `raw.git`.
3. `github_extractor` (in `brain-extractor-realtime`) parses, validates, runs
   PII gate, batches, and emits `DecisionAtom` + `CodeAtom` to Neo4j AND
   to `atoms.decision` / `atoms.code` topics.
4. `change_correlator` parses the PR body for `<!-- change-id: chg_<ulid> -->`,
   stamps `change_id` on every emitted atom (confidence = 1.0).
5. `change_edge_linker` consumes `atoms.*` and writes
   `(:ChangeAtom {id})-[:HAS_DECISION]->(:DecisionAtom)` + updates the
   denormalized counts + recomputes `readiness_score`.
6. `intel_overlay_linker` consumes new `DependencyAtom`s and writes
   `INTRODUCES_RISK` edges to `ExternalIntelAtom` (CVE/GHSA/EPSS/KEV).
7. `assembler` pre-warm task fires from the webhook handler, builds
   `pr_review` AND `change_view` bundles, stores in Redis with 10min TTL.
8. When PR Analysis runs ~30s later it hits the warm cache → <100ms response.

## Latency budgets (p95)

See V1 plan §8d.1.

| Consumer                     | p95     |
|------------------------------|---------|
| Governance dashboard         | 200ms   |
| Change View timeline (cache) | 250ms   |
| IDE hook guidance            | 500ms   |
| Verify deterministic         | 500ms   |
| PR review context            | 800ms   |
| Phase 3 drift                | 1500ms  |
| Verify with `?explain=true`  | 2000ms  |
| Slack NL Q&A                 | 3000ms  |
| Atom write (extractor→graph) | 2000ms  |

## Accuracy targets

- Retrieval precision@10 ≥ 90%
- Hallucination rate < 0.5%
- Expected Calibration Error < 0.05
- `change_id` correlation coverage ≥ 95% on PRs from `secure_intent`

## Bring-up

```bash
cp brain/.env.brain.example .env.brain
docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml --env-file .env.brain up -d
```

Service health: `curl http://localhost:18080/health`
