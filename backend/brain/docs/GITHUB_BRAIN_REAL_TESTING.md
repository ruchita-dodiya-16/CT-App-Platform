# GitHub + CognitivTrust + Brain — real testing guide

This guide ties together **GitHub App setup on the platform**, **how events reach the Brain**, and **how to read Brain API responses** when you validate end-to-end.

**Full E2E (every API, what to verify, graph in Postman + UI):** [`E2E_BRAIN_API_AND_GRAPH.md`](E2E_BRAIN_API_AND_GRAPH.md)

---

## 1. Two different “GitHub” connections (do not mix them up)

| What | Credential | Purpose |
|------|-------------|---------|
| **Login with GitHub** | GitHub **OAuth App** (`GH_CLIENT_ID` / `GH_CLIENT_SECRET`) | User signs into CognitivTrust. **Does not** connect repos. |
| **Org integration (repos, PRs, webhooks)** | GitHub **App** (`GH_APP_ID`, `GH_APP_PRIVATE_KEY`, `GH_APP_WEBHOOK_SECRET`, `GH_APP_SLUG`) | Repositories, PR analysis, **webhooks** to your API. **This** is what you need for “real GitHub testing.” |

Official developer setup (create apps, permissions, env vars):
[`docs/features/integrations/github.md`](../../docs/features/integrations/github.md)

User flow in the product: **Settings → Integrations → GitHub** (see also [`docs/features/integrations/user-guide.md`](../../docs/features/integrations/user-guide.md)).

**Webhook URL** configured on the GitHub App (must match your **public** API base):

`{API_BASE}/v1/plugins/github/webhooks`

Example: `https://your-ngrok-host.ngrok-free.app/api/v1/plugins/github/webhooks` if your stack exposes the backend under `/api`.

**Local dev:** GitHub cannot call `localhost`. Use **ngrok** (or similar) and put that URL in the GitHub App’s webhook field, then set platform `API_BASE` / CORS so GitHub’s delivery and browser OAuth agree. Details are in `github.md` above.

---

## 2. How GitHub activity becomes “Brain data”

1. GitHub sends a webhook → **platform backend** `POST /v1/plugins/github/webhooks`.
2. The GitHub plugin handles the event (PR opened, push, etc.).
3. If **`BRAIN_ENABLED=true`** in the **backend** environment (root **`.env`**, loaded by `backend` / `celery-worker`), the **brain bridge** publishes a JSON payload to Redpanda topic **`raw.git`** (`fork_emit_raw_git`). This is **asynchronous** and **non-blocking** (failures are logged, not returned to GitHub).
4. **`brain-extractor-stream`** (and related extractors) consume **`raw.git`**, normalize events, emit **`atoms.*`** messages; **`brain-linker-runtime`** links atoms in **Neo4j**.
5. **brain-api** reads Neo4j and serves **`GET /v1/changes`**, **`GET /v1/atoms`**, **`POST /v1/query`**, etc.

So: **GitHub never talks to brain-api directly.** The path is: **GitHub → platform backend → Redpanda (`raw.git`) → Brain workers → Neo4j → brain-api.**

**Environment (typical Docker):**

- In **`.env`** (used by `backend` / `celery`): `BRAIN_ENABLED=true` so `raw.git` emits.
- Optional: `BRAIN_REDPANDA_BOOTSTRAP=redpanda:9092` if not using the default (see `backend/services/brain_bridge/client.py`).
- **`BRAIN_PR_ANALYSIS`** gates **PR analysis enrichment** and **prewarm** calls to brain-api; **`raw.git` fork-emit** itself is gated only on **`BRAIN_ENABLED`**.

Integration matrix: [`brain/INTEGRATIONS.md`](../INTEGRATIONS.md).

---

## 3. Suggested end-to-end test (after GitHub App is installed)

1. **Connect GitHub** in the UI: **Settings → Integrations → GitHub** → install the app on a **test org/repo**.
2. Confirm **webhook deliveries** in GitHub: App → Advanced → Recent Deliveries (expect **200** from your `…/v1/plugins/github/webhooks`).
3. Open a **pull request** in the connected repo (or push a commit, depending on what you want to exercise).
4. Wait **10–30 seconds** for **`brain-extractor-stream`** + **linker** to process (depends on load).
5. Call Brain API with a JWT whose **`org_id`** matches the **CognitivTrust org** tied to that GitHub installation (same org you use in the app).

**Correlate a PR to a Change in Brain:** put a marker in the PR body (your product / linker conventions may expect a ULID or short id), e.g. `<!-- change-id: your-change-id -->`, so **`change_correlator`** can attach events to one **`ChangeAtom`**. If you skip the marker, you may still get **code / review / merge** atoms, but a single **Change** row may be missing or generic until correlation rules match.

---

## 4. How to read Brain API results (plain English)

Use **Postman** (desktop app) or **curl** against **`http://localhost:18080`** (or your published brain-api URL). Mint a JWT: `bash brain/tools/print_dev_jwt.sh` (must match `BRAIN_JWT_*` in brain-api). Collection: [`brain/docs/postman/Brain-API.postman_collection.json`](postman/Brain-API.postman_collection.json).

### `GET /v1/changes`

- **`items`**: each entry is one **Change** (rolling “unit of work”) stored as a **`ChangeAtom`** in Neo4j.
- **`id`**: change identifier (e.g. correlator-minted id).
- **`payload` / top-level fields** (shape varies by materialization): often includes **status**, **readiness** band/score, **title/summary**, counts. Empty or “unknown” usually means **not enough events** linked yet, not that the API is broken.
- **What to look for after a real PR:** a **new** `id` or an **updated** row whose timestamps / status move from intent → review → merged as events arrive.

### `GET /v1/changes/{id}`

- One **Change** record: readiness, owner hints, denormalized counters. Good sanity check when you know **`id`** from the list.

### `GET /v1/changes/{id}/timeline`

- Built by **brain-assembler** (`change_view` strategy), not a raw Neo4j dump.
- Response is a **bundle**: timeline steps, narrative blocks, readiness explanations — **structure is assembler-specific**. If you see **504**, the assembler timed out (still check Neo4j via `/v1/query`).

### `GET /v1/changes/{id}/graph`

- **`nodes` / `edges`**: graph for UIs. Includes **Neo4j relationships** when present, plus **`CHANGE_SCOPE`** edges between the change and atoms that share **`change_id`**.

### `GET /v1/atoms` and `POST /v1/query`

- **`items[].atom`** (query) or **`items`** (list atoms): individual **facts** (code, review, decision, intent, …) with **`type`**, **`id`**, **`change_id`**, **`payload`**, **`confidence`**, etc.
- **After a GitHub PR event:** look for types like **`code`**, **`review`**, **`merge`**, **`decision`** with **`source_system`** / repo fields pointing at GitHub.

### `POST /v1/atoms` → **202 Accepted**

- Means: “**accepted onto the bus**,” **not** “already in Neo4j.” Expect a short delay before **`GET /v1/atoms/{id}`** returns **200**.

### `POST /v1/context`

- **Assembler output** for a **strategy** (`ide_guidance`, `change_view`, `pr_review`, …). Use this when you care about **LLM-ready context**, not raw graph rows.

### `POST /v1/feedback` → **202**

- Human signal (thumbs, approve/reject, etc.) published to **`atoms.feedback`** for learning / calibration.

### `GET /v1/review-queue` / `POST …/decide`

- **Postgres** triage queue (low-confidence atoms). Not the same as “all PRs”; it’s **uncertainty sampling**.

### `GET/POST /v1/admin/connectors`

- **Admin JWT only.** YAML-backed **generic ingest** configs — separate from GitHub App.

---

## 5. Postman — right after analysis completes (run in order)

Use the **Postman desktop app** (not Safari web) so `localhost` works. Import [`brain/docs/postman/Brain-API.postman_collection.json`](postman/Brain-API.postman_collection.json) + environment, set **`brain_jwt`**, then open folder **12 — After PR / analysis** and run **12a → 12m** in order.

| Step | Request | What you should see |
|------|---------|------------------------|
| **12a** | `GET /v1/changes?limit=30` | **`items`** includes your work. Copy the right **`id`** into **`demo_change_id`** (collection or environment). Use the id from `<!-- change-id: … -->` if you used that marker. |
| **12b** | `GET /v1/changes/{{demo_change_id}}` | **200** + one change object (readiness, payload). **404** → wrong id or JWT **`org_id`** not the CT org for this data. |
| **12c** | `POST /v1/query` (structured `change_id`) | **`items`** with **`atom`** objects: proof that atoms landed for this change. |
| **12d** | `GET /v1/atoms?change_id=…` | Same facts, list shape; pick an atom **`id`** → set **`sample_atom_id`** for feedback. |
| **12e** | `GET …/graph` | **`nodes` / `edges`** (graph view data). |
| **12f** | `GET …/timeline` | Assembler **timeline** JSON. **504** = slow assembler; graph/query still useful. |
| **12g** | `GET /v1/decisions?change_id=…` | Decisions tied to the change (may be empty if none materialized). |
| **12h** | `GET /v1/agent-actions?…` | Broader agent audit window (optional). |
| **12i** | `POST /v1/context` `change_view` | Bundle from assembler (compare with 12f). |
| **12j** | `POST /v1/context` `pr_review` | Set **`github_repo`** and **`github_pr`** to your real `owner/repo` and PR number first. |
| **12k** | `POST …/verify` | Verdict JSON; **429** if you repeat too fast (rate limit). |
| **12l** | `GET /v1/review-queue` | May be **empty** — only uncertainty-triage rows, not “every PR”. |
| **12m** | `POST /v1/feedback` | **202** after **`sample_atom_id`** is set from **12c/12d**. |

**JWT `org_id`:** `print_dev_jwt.sh` defaults to **`org_id: 1`**. If your CT org is not `1`, mint a JWT with the same secret/aud/iss but your real **`org_id`**, or analysis data under org 1 will not match your token.

**Structured query body:** folder **12** uses `"org_id": 1` in JSON — change to your org if needed (must match JWT for non-admin).

---

## 6. Real path (no demo seed) — GitHub → extractors → graph

`chg_8a2f` comes from **`make brain-seed` / demo producers**. To see **only live extractor output** for your repo:

### A. Stop re-seeding the demo

Avoid **`make brain-seed`** while validating real GitHub traffic (it replays the fixed demo sequence). Demo and live data can **coexist** in Neo4j; you pick the right change by **`id`** / **recency** / **marker** (below).

### B. Keep the live pipeline on

| Layer | Requirement |
|--------|-------------|
| Platform | **`BRAIN_ENABLED=true`** in root **`.env`** for `backend` / `celery-worker` → events go to **`raw.git`**. |
| Brain | **`brain-extractor-stream`** + **`brain-linker-runtime`** running (consume `raw.git`, materialize Neo4j). |
| GitHub | App installed on your org; webhooks **200** to `…/v1/plugins/github/webhooks`. |
| JWT | Postman / UI token **`org_id`** = CognitivTrust org tied to that GitHub installation (same org raw events use). |

### C. Tie a real PR to one Change (recommended for a clean graph)

The **GitHub extractor** stamps **`change_id`** from (in order of common use):

1. PR description: **`<!-- change-id: chg_YOURTOKEN -->`**
2. Branch name containing **`chg_YOURTOKEN`** (see `id_minter.py` regex).

Mint a **new** id (real path, not `chg_8a2f`):

```bash
python3 -c "from ulid import ULID; print(f'chg_{ULID()}')"
```

Put that line in the PR body, e.g. `<!-- change-id: chg_01ARZ3NDEKTSV4RRFFQ69G5FAV -->`, then open/update the PR so webhooks fire.

**Why:** all atoms emitted for that PR share **`change_id`**, and **`GET /v1/changes/{id}/graph`** draws **that** subgraph (`CHANGE_SCOPE` + real edges when the linker adds them).

### D. If you skip the marker

**`change_correlator`** may still **mint** a new `chg_<ULID>`** for orphan `raw.git` events (see correlator logic). Then **`GET /v1/changes?limit=50`** — pick the newest row that is **not** `chg_8a2f` (or sort mentally by **`ingest_time` / `event_time`**). Use that **`id`** as **`demo_change_id`** in Postman and in **Brain → Graph** (seed field).

### E. Prove extractors ran (before the graph)

1. **`docker logs brain-extractor-stream`** (last minutes) — look for `github_extractor` / `raw.git` / no repeated errors.
2. **`POST /v1/query`** with `filter.change_id` = your marker id — expect **`items`** with atoms (`code`, `decision`, `review`, …) and **`source_system`** like **`github_extractor`**.
3. **`GET /v1/changes/{your_id}/graph`** — should show **multiple nodes** once atoms exist with that **`change_id`**.

### F. See it in the product graph

1. **`VITE_BRAIN_ENABLED=true`** and Brain API URL correct (see `USER_TESTING.md`).
2. Open **`/app/brain/graph`** (or your app base + **`/brain/graph`**).
3. Enter your **`chg_<ULID>`** (the marker id), Enter — the page calls **`GET /v1/changes/{id}/graph`**.

Same URL in Postman folder **12e** for debugging.

---

## 7. If “nothing shows up” in Brain after GitHub activity

Check in order:

| Step | What to verify |
|------|----------------|
| A | GitHub **webhook deliveries** are **200** (signature + URL correct). |
| B | **`BRAIN_ENABLED=true`** in **`.env`** for **backend** (and restart `backend` / `celery-worker`). |
| C | **`brain-extractor-stream`** and **`brain-linker-runtime`** containers are **up** (see [`brain/INTEGRATIONS.md`](../INTEGRATIONS.md) §4). |
| D | Redpanda has consumers on **`raw.git`** (logs on stream extractor). |
| E | JWT **`org_id`** matches the org that owns the GitHub installation in CT. |
| F | PR body includes **`change-id`** marker if you expect a single **`ChangeAtom`** row to tie everything together. |

---

## 8. Where to read more

| Doc | Content |
|-----|---------|
| [`docs/features/integrations/github.md`](../../docs/features/integrations/github.md) | OAuth vs App, env vars, ngrok, webhook URL. |
| [`brain/INTEGRATIONS.md`](../INTEGRATIONS.md) | Platform → Brain flags, topics, extractors. |
| [`brain/docs/postman/BRAIN_API_OWNER_GUIDE.md`](postman/BRAIN_API_OWNER_GUIDE.md) | All brain-api routes + Postman + localhost note. |
| [`brain/GETTING_STARTED.md`](../GETTING_STARTED.md) | Stack, seed, smoke, troubleshooting. |

When in doubt, open **`GET {brain-api}/docs`** on a running **brain-api** for live request/response schemas.
