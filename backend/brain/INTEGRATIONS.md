# Context Brain V1 — Integration Status

This document is the single source of truth for **which platform surfaces are
wired into the Brain today**, what flag activates each one, and what is still
a stub. Keep it short and accurate; update on every PR that touches the bridge.

The Brain is **additive**: every integration is a no-op when its
`BRAIN_*` flag is off (default). Enable per environment in `.env`.

---

## 1. HTTP integrations (platform → brain-api)

These run inside the existing platform process; they call brain-api over HTTP
through `backend/services/brain_bridge/`. All are gated by `BRAIN_ENABLED`
plus the surface-specific flag.

| Surface | Module that calls the bridge | Bridge function | Flag(s) | Status |
|---|---|---|---|---|
| **PR analysis** (Celery task) | `backend/tasks/pr_analysis_tasks.py` | `pr_review_bundle()` | `BRAIN_PR_ANALYSIS` | wired |
| **GitHub webhooks** | `backend/plugins/version_control/github/plugin.py` | `fork_emit_raw_git()` + `prewarm_pr()` | `BRAIN_PR_ANALYSIS` | wired |
| **Azure DevOps webhooks** | `backend/plugins/version_control/azure_devops/plugin.py` | `fork_emit_raw_ado()` | `BRAIN_PR_ANALYSIS` | wired |
| **Slack** | `backend/plugins/chat/slack/plugin.py` | `fork_emit_raw_chat()` + `bridge_brain_api()` | `BRAIN_SLACK` | wired |
| **Linear / Jira tickets** | `backend/plugins/ticket_orchestration/linear/plugin.py`, `backend/plugins/platform/atlassian_forge/plugin.py` | `fork_emit_raw_ticket()` | `BRAIN_ENABLED`, `BRAIN_TICKET_BACKFILL` for history | wired |
| **Notion / Confluence docs** | `backend/plugins/knowledge_base/notion/plugin.py`, `backend/plugins/platform/atlassian_forge/plugin.py` | `fork_emit_raw_docs()` | `BRAIN_ENABLED`, `BRAIN_DOCS_BACKFILL` for history | wired |
| **Governance API** (`POST /api/v1/governance/check`) | `backend/api/v1/routes/governance.py` | `fork_emit_raw_ide()` + `fork_emit_governance_verdict()` + `enrich_governance_response()` | `BRAIN_GOVERNANCE`, `BRAIN_IDE_GUIDANCE` | wired |
| **IDE / Cursor / Phase 3 baseline** | `backend/ai_engine/phase3/wrappers/baseline_wrapper.py` | `request_phase3_baseline()` | `BRAIN_PHASE3` | wired |
| **Project Analysis pipeline** | `backend/project_analysis/meta_orchestrator_agent.py` | `fork_emit_pa_atoms()` | `BRAIN_ENABLED` (always on if base flag set) | wired |
| **Policy engine** | `backend/services/governance/policy_engine.py` | bridge import for verify hooks | `BRAIN_VERIFY_AGENT` | wired |

All eight surfaces follow the same pattern:

```python
from backend.services.brain_bridge import flags, <bridge_fn>
if flags.<surface>:
    <bridge_fn>(...)   # never raises into platform code; logs & swallows
```

So flipping a flag from `false` → `true` per environment is the only switch
needed to start sending traffic to the Brain.

---

## 2. Outbound emit channels (platform → Redpanda raw.* topics)

Set by the same fork-emit calls above. Topic ↔ source mapping:

| Topic | Producer | Consumer (atom extractor) |
|---|---|---|
| `raw.git` | GitHub plugin | `extractors/github_extractor` |
| `raw.ado` | Azure DevOps plugin | `extractors/azure_devops_extractor` |
| `raw.ide` | Governance API + Cursor MCP | `extractors/ide_extractor` |
| `raw.chat` | Slack plugin | `extractors/slack_extractor` |
| `raw.ticket` | Linear + Jira plugins, ticket backfill | `extractors/ticket_extractor` |
| `raw.docs` | Notion + Confluence plugins, docs backfill, uploaded docs | `extractors/docs_extractor` |
| `raw.pa` | Project Analysis | `extractors/project_analysis_extractor` |
| `raw.governance` | Governance API | `extractors/governance_extractor` |

---

## 3. Brain-side extractors

Each extractor declares which `raw.*` topic it consumes via `consume_topics`
(see `brain/extractors/extractors/*/extractor.py`).

| Extractor | Consumes | Atom types emitted | Status |
|---|---|---|---|
| `github_extractor` | `raw.git` | code, function, change, decision, review, merge, person | code present |
| `azure_devops_extractor` | `raw.ado` | (same as github) | code present |
| `ide_extractor` | `raw.ide` | ide_prompt, intent | code present |
| `slack_extractor` | `raw.chat` | discussion, decision | code present |
| `ticket_extractor` | `raw.ticket` | ticket, epic, sprint, okr, roadmap_item | wired |
| `docs_extractor` | `raw.docs` | document, rfc, adr, pattern, antipattern, library_recommendation | wired |
| `governance_extractor` | `raw.governance`, `raw.ide` | governance_trace, decision | code present |
| `project_analysis_extractor` | `raw.pa` | code, function, threat, dependency | code present |
| `code_extractor` | `raw.git`, `raw.ado` | code, function, import | code present |
| `change_correlator` | `raw.ide`, `raw.git`, `raw.ado`, `raw.runtime`, `raw.generic` | change | code present |
| `verification_extractor` | `atoms.verification` | verification | code present |
| `external/*` (NVD, GHSA, EPSS, CISA, OSV, MITRE family) | (polling) | external_intel, cwe, mitre_*, exploitability, known_exploited | code present |

---

## 4. Known gaps (V1 → V1.1)

These are tracked here so the smoke test and docs stay honest.

1. **`brain-extractor-stream` (compose) materialises `raw.*` → Neo4j.** The
   `brain-extractor-realtime` service still runs **Celery** for scheduled work;
   webhook-style extractors run in **`brain-extractor-stream`**
   (`python -m extractors._framework.stream_runner`), which supervises every
   `WebhookExtractor.consume_loop()`. **`brain-linker-runtime`** runs the
   real-time aiokafka linkers (`change_edge_linker`, …); Celery
   `brain-linker-worker` remains for batch jobs only.

   If those containers are stopped, `make brain-seed` will enqueue bus events
   that are not written to Neo4j until the stream worker is back.

2. **MCP gateway not wired into Cursor's MCP config by default.** The
   `brain-mcp` container is built and runs on demand (profile `mcp`); a
   one-line snippet has to be added to `~/.cursor/mcp.json` to activate it
   per developer.

3. **LiteLLM + Langfuse are optional profiles.** Enable with
   `--profile llm,observability` only when you need cost-controlled LLM
   routing or per-call traces.

---

## 5. Frontend integration

| Route | Component | Flag |
|---|---|---|
| `/brain/changes` | `pages/brain/changes/ChangesList.jsx` | `VITE_BRAIN_ENABLED=true` |
| `/brain/changes/:id` | `pages/brain/changes/ChangeView.jsx` | `VITE_BRAIN_ENABLED=true` |
| `/brain/graph` | `pages/brain/graph/CytoscapeGraph.jsx` | `VITE_BRAIN_ENABLED=true` |
| `/brain/review-queue` | `pages/brain/review-queue/ReviewQueue.jsx` | `VITE_BRAIN_ENABLED=true` |
| `/brain/admin/connectors` | `pages/brain/admin/GenericConnectorAdmin.jsx` | `VITE_BRAIN_ENABLED=true` |

The frontend points at `${VITE_BRAIN_API_URL}` when set; otherwise it uses the
same-origin nginx proxy (`/app/brain-api`, see `frontend/nginx.conf`).
and reuses the platform JWT from `localStorage.ct_jwt`. See
`brain/USER_TESTING.md` for the end-user click-through flow and the
nginx proxy block needed to expose `brain-api` under the same origin.
