# End-to-end: APIs, verification, and graph visualization

This is a **step-by-step lab** to prove **real GitHub (or bus) traffic → extractors → Neo4j → brain-api → graph**, with **exact endpoints**, **what to look for**, and **three ways to visualize the graph**.

**Prerequisites:** Brain stack up, **`BRAIN_ENABLED=true`** on platform **`backend`**, GitHub App webhooks **200**, **`brain-extractor-stream`** + **`brain-linker-runtime`** running. JWT mint: `bash brain/tools/print_dev_jwt.sh` (must match **`BRAIN_JWT_*`** and **`org_id`** = CT org for this data, often `1`).

**Base URL:** `BRAIN_BASE=http://localhost:18080` (or your port). Every **`/v1/*`** call below needs:

`Authorization: Bearer <JWT>`

---

## Pipeline (what talks to what)

```
GitHub webhook → CT backend POST /v1/plugins/github/webhooks
       → Redpanda topic raw.git
       → brain-extractor-stream (github_extractor + change_correlator, …)
       → atoms.* topics → brain-linker-runtime → Neo4j (:Atom, :ChangeAtom, …)
       → brain-api GET /v1/changes, POST /v1/query, GET /v1/changes/{id}/graph
       → Browser: /brain/graph + same JWT (platform session)
```

---

## Phase 0 — Health (no JWT)

| Step | API | Method | URL | Pass criteria |
|------|-----|--------|-----|----------------|
| 0a | Liveness | `GET` | `{BRAIN_BASE}/health` | `200`, JSON `"status":"ok"`. |
| 0b | Readiness | `GET` | `{BRAIN_BASE}/ready` | `200` and `"status":"ok"`; if `503`, fix Neo4j/Redis/Redpanda before E2E. |

---

## Phase 1 — Pick a real `change_id` for this PR

1. Mint a new id (must match `chg_<token>` rules used in PR body):

   ```bash
   docker exec brain-api python -c "from ulid import ULID; print(f'chg_{ULID()}')"
   ```

2. Add to your **open PR description** (GitHub):

   `<!-- change-id: chg_01ARZ3NDEKTSV4RRFFQ69G5FAV -->`
   (replace with your minted value.)

3. **Save** the PR description or **push a sync commit** so GitHub sends a webhook (or close/reopen PR if your workflow allows).

**Verify upstream (not brain-api):** GitHub App → **Advanced** → **Recent Deliveries** → latest `pull_request` → **Response 200** from your platform.

---

## Phase 2 — Wait for async pipeline

Wait **15–60 seconds** (first time can be longer). Optionally watch:

```bash
docker logs --tail 80 brain-extractor-stream
```

Look for activity on **`raw.git`** / **`github_extractor`** without repeating tracebacks.

---

## Phase 3 — Brain API: discover and verify data

Replace `YOUR_CHANGE_ID` with the **`chg_…`** from Phase 1. Replace `YOUR_ORG` with JWT `org_id` (integer).

### 3a — List changes (discover id if you only used correlator mint)

| Field | Value |
|-------|--------|
| **API** | `GET /v1/changes` |
| **URL** | `{BRAIN_BASE}/v1/changes?limit=50` |
| **Query** | Optional: `status`, `band`, `owner`, `cursor` |

**Verify:**

- **`count`** ≥ 1.
- Find row where **`id`** equals **`YOUR_CHANGE_ID`** (or newest non-demo id if you skipped marker).
- **`payload.status`**, **`readiness_band`**, **`last_event_at`** update as materialization runs.

**Failure:** Empty list but GitHub webhooks OK → wrong **`org_id`** in JWT, extractors down, or **`BRAIN_ENABLED`** false on backend.

---

### 3b — Single change (sanity)

| Field | Value |
|-------|--------|
| **API** | `GET /v1/changes/{change_id}` |
| **URL** | `{BRAIN_BASE}/v1/changes/YOUR_CHANGE_ID` |

**Verify:** `200`, JSON includes **`id`**, **`type`**: `"change"`, **`org_id`**, **`payload`**.

**Failure:** `404` → wrong `change_id` or JWT org mismatch.

---

### 3c — Raw atoms for this change (proof extractors + linker)

| Field | Value |
|-------|--------|
| **API** | `POST /v1/query` |
| **URL** | `{BRAIN_BASE}/v1/query` |
| **Body** | See below |

```json
{
  "org_id": YOUR_ORG,
  "mode": "structured",
  "filter": {
    "change_id": "YOUR_CHANGE_ID",
    "limit": 80
  }
}
```

**Verify:**

- **`count`** > 0 (often many rows for a real PR).
- Each **`items[i].atom`** has **`type`** (e.g. `code`, `decision`, `review`, `merge`, …), **`id`**, **`change_id`** = your id.
- **`source_system`** often **`github_extractor`** or linker-related values for Git-backed facts.

**Failure:** `count: 0` → marker not in PR/branch, wrong org, or pipeline not yet written (wait + re-check logs).

**Alternate same data:**

| **API** | `GET /v1/atoms?change_id=YOUR_CHANGE_ID&limit=80` |
|---------|-----------------------------------------------------|

**Verify:** **`items`** array of atoms; same ids as in 3c.

---

### 3d — Graph payload (nodes + edges for visualization)

| Field | Value |
|-------|--------|
| **API** | `GET /v1/changes/{change_id}/graph` |
| **URL** | `{BRAIN_BASE}/v1/changes/YOUR_CHANGE_ID/graph?limit=200` |

**Verify:**

- **`change_id`** matches request.
- **`nodes`**: length ≥ 1; should include **your change** plus **neighbor atoms** sharing `change_id` (**`CHANGE_SCOPE`** edges) and any Neo4j relationships the linker created.
- **`edges`**: array of `{ "src", "dst", "type" }`. Non-empty **`CHANGE_SCOPE`** edges mean atoms are tied to the change by property; other **`type`** values are real relationship types from Neo4j.

**Failure:** Only one node, zero edges → no atoms with that **`change_id`** yet (re-run 3c) or linker has not linked by relationship (graph still shows hub via cohort query if atoms share `change_id`).

---

### 3e — Timeline (assembler narrative, optional)

| Field | Value |
|-------|--------|
| **API** | `GET /v1/changes/{change_id}/timeline` |
| **URL** | `{BRAIN_BASE}/v1/changes/YOUR_CHANGE_ID/timeline` |

**Verify:** `200` and a JSON bundle (shape from **brain-assembler** `change_view`). **504** = assembler timeout; graph + 3c still valid for “extractors worked.”

---

### 3f — Decisions ledger (optional)

| **API** | `GET /v1/decisions?change_id=YOUR_CHANGE_ID&limit=50` |

**Verify:** **`items`** may list **`DecisionAtom`** payloads for approvals/rejections tied to that change when materialized.

---

## Phase 4 — Visualize the graph (three ways)

### A. Postman (structured view)

1. Import [`brain/docs/postman/Brain-API.postman_collection.json`](postman/Brain-API.postman_collection.json).
2. Set **`brain_jwt`**, **`brain_base`**, set **`demo_change_id`** = **`YOUR_CHANGE_ID`** (or call **12e** after editing URL).
3. Run **`GET …/graph`**. Copy **`nodes`** / **`edges`** into a JSON formatter or spreadsheet: each **node** = one vertex; each **edge** = `src` → `dst` labeled **`type`**.

### B. Browser address bar (quick)

Same host as Postman:

`GET {BRAIN_BASE}/v1/changes/YOUR_CHANGE_ID/graph?limit=200`
(with Bearer token: use a REST client; raw browser tab won’t send JWT unless you use a plugin).

### C. CognitivTrust UI (intended UX)

1. **`VITE_BRAIN_ENABLED=true`**, frontend env points **brain-api** correctly (see [`brain/USER_TESTING.md`](../USER_TESTING.md)).
2. Log in to the **same CT org** as JWT `org_id`.
3. Open **`/app/brain/graph`** (or `{BASE}/brain/graph` depending on `BASE_URL`).
4. Put **`YOUR_CHANGE_ID`** in the text field, press **Enter**.
5. **Expected:** Cytoscape canvas shows colored nodes; dragging/zooming works. If blank: open DevTools → **Network** → confirm **`…/v1/changes/YOUR_CHANGE_ID/graph`** returns **200** and non-empty **`nodes`**.

---

## Phase 5 — Optional cross-checks

| API | Purpose |
|-----|---------|
| `POST /v1/context` body `{"org_id":YOUR_ORG,"strategy":"change_view","inputs":{"change_id":"YOUR_CHANGE_ID"}}` | Same story as timeline via assembler. |
| `POST /v1/context` `strategy":"pr_review"` with `repo` + `pr_number` | PR-shaped bundle (inputs must match assembler). |
| `GET /v1/review-queue?org_id=YOUR_ORG&status=pending` | Postgres triage; often empty unless uncertainty layer queued rows. |
| `GET /v1/ready` again | After load, still healthy. |

---

## Quick reference table (copy for runbooks)

| Order | Method | Path | Auth | Purpose |
|-------|--------|------|------|---------|
| 1 | GET | `/health` | No | Liveness |
| 2 | GET | `/ready` | No | Deps |
| 3 | GET | `/v1/changes?limit=50` | Bearer | Find `change_id` |
| 4 | GET | `/v1/changes/{id}` | Bearer | Change detail |
| 5 | POST | `/v1/query` structured `change_id` | Bearer | List atoms |
| 6 | GET | `/v1/atoms?change_id={id}&limit=80` | Bearer | Same atoms, list API |
| 7 | GET | `/v1/changes/{id}/graph?limit=200` | Bearer | **Graph JSON** |
| 8 | GET | `/v1/changes/{id}/timeline` | Bearer | Assembler timeline |
| 9 | GET | `/v1/decisions?change_id={id}` | Bearer | Decisions |
| 10 | UI | `/brain/graph` + id | Session JWT | **Visual graph** |

---

## Related docs

| Doc | Use |
|-----|-----|
| [`GITHUB_BRAIN_REAL_TESTING.md`](GITHUB_BRAIN_REAL_TESTING.md) | GitHub vs OAuth, real path without demo, Postman folder 12 |
| [`postman/Brain-API.postman_collection.json`](postman/Brain-API.postman_collection.json) | Import into Postman (includes folder **12 — After PR / analysis**) |
| [`INTEGRATIONS.md`](../INTEGRATIONS.md) | Flags, topics, services |
| [`USER_TESTING.md`](../USER_TESTING.md) | Frontend + nginx |

---

## PRS v2 Readiness

Use the v2 readiness paths when you need the executive-facing readiness surface for an open change or a project:

- `GET /v2/changes/{change_id}/readiness`
- `GET /v2/changes/{change_id}/readiness/history`
- `GET /v2/changes/{change_id}/readiness/explain`
- `GET /v2/projects/{project_id}/readiness`
- `GET /v2/projects/{project_id}/readiness/timeseries`
- `GET /v2/projects/{project_id}/readiness/changes`
- `GET /v2/projects/{project_id}/readiness/projection?change_id=...`
- `POST /v2/prs/presentation`

The v2 surface returns the deterministic readiness score, band, confidence, and merge verdict together with human-readable text rendered from deterministic facts only. The broker endpoint (`POST /v2/prs/presentation`) is the UI-facing entry point for the Readiness tab and returns the same stable presentation contract that future PR, Slack, CI, and MCP surfaces will consume.
