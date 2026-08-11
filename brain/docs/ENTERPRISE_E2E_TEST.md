# Enterprise end-to-end test — “Is the Brain real, useful, and grounded?”

This is a **step-by-step lab** that exercises the **whole** Brain wired path:

1. **Real GitHub PR** → backend webhook → Brain bus → **`ChangeAtom`**.
2. **Governance / Policy** → `raw.governance` + `raw.ide` → atoms.
3. **Project Analysis** → `raw.pa` → atoms with a `change_id` per project.
4. **External feeds** (NVD, CISA KEV, OSV, MITRE ATT&CK / CWE / CAPEC / ATLAS / D3FEND, GHSA, EPSS, OWASP, NIST/CIS) → `org_id = 0` system tenant.
5. **Linkers** stitch graph edges (e.g. `INTRODUCES_RISK` from your dependency atoms to system intel).
6. **brain-api / Postman / `/brain/graph` UI** show the result with **provenance** for each citation.

> Anyone can run this top-to-bottom — copy each block, paste, read the **expected** output, and decide pass/fail.

Pre-reqs already done (per your message):

- GitHub App installed on `localhost` CT site with `BRAIN_ENABLED=true` on `backend`.
- A Governance **Policy** created.
- **Two projects** integrated and analysed.

If those are not done, see `brain/RUNBOOK.md` and `brain/USER_TESTING.md`.

Throughout this doc:

```bash
export BASE=http://localhost:18080
export JWT=$(bash brain/tools/print_dev_jwt.sh)
export ORG=1
```

`org_id=1` is the **CT tenant**. External feeds live under **`org_id=0`** (system tenant) by design — see `brain/docs/adr/012-external-feed-minio-cache.md`. They are visible **only via direct Cypher** (Neo4j Browser / `cypher-shell`), then **projected** per-tenant by `intel_overlay_linker` once your dependency atoms exist.

---

## Phase 0 — Stack health

```bash
curl -sS "$BASE/health"
curl -sS "$BASE/ready"
docker ps --format '{{.Names}}\t{{.Status}}' | grep -E 'brain-|neo4j|redpanda|postgres-brain|minio'
```

**Expected:**

- `/health` → `{"status":"ok",...}`.
- `/ready` → all three deps `ok`: `redpanda`, `redis`, `neo4j`.
- All `brain-*`, `neo4j-brain`, `redpanda`, `postgres-brain`, `minio` containers **Up**.

If anything is unhealthy, fix that first; nothing below will pass.

---

## Phase 1 — Verify what the Brain *currently* knows

This is the **truth pass**. Ignore docs; only believe the API + Neo4j.

### 1a. Atom counts per tenant + per source (ground truth)

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom) WITH n.type AS t, n.org_id AS org, count(*) AS c
   RETURN t, org, c ORDER BY org, t"
```

**Expected (after Phase 4 below):**

- **Org 1 (your tenant):** rows for `change`, `decision`, `review`, `merge`, `code`, `verification`, `agent`, `intent`, …
- **Org 0 (system tenant):** rows for `external_intel`, `known_exploited`, `cwe`, `compliance_framework`, `exploitability`, `adversarial_ai`, …

### 1b. Per-source breakdown (proves which feeds wrote data)

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom {org_id:0}) WITH n.source_system AS s, count(*) AS c
   RETURN s, c ORDER BY s"
```

**Expected example (live, 2026-05-12):**

```
"cis_v8", 8
"cisa_kev", 1590
"epss", 1000
"ghsa", 100
"mitre_atlas", 170
"mitre_cwe", 25
"nist_csf", 9
"owasp", 10
```

If a row is missing, see **Phase 5** (force-poll that feed) and **Known upstream issues** at the end.

### 1c. Discover changes for your tenant via brain-api

```bash
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes?limit=50" | jq '.items[] | {id, title: .payload.title, status, band: .readiness_band}'
```

**Expected:** One row per real or seeded change, each with a `chg_<ULID>` id. Demo seed `chg_8a2f` is the ground truth baseline (graph + timeline always populated).

---

## Phase 2 — GitHub PR → Brain (real ingestion)

**Goal:** Prove that a PR you actually opened/edited produced a `ChangeAtom` with the marker id, and (where wired) `decision` + later `review` / `merge` atoms.

### 2a. Mint a fresh `change_id`

```bash
docker exec brain-api python -c "from ulid import ULID; print(f'chg_{ULID()}')"
```

Save it as `CID`:

```bash
export CID=chg_01YOURNEWULIDHERE
```

### 2b. Put the marker on a PR description (PR body, not a comment)

For your own PRs the easiest way without GitHub CLI is the API:

```bash
# Set your own NEW token in the shell ONLY (never paste here):
# export GITHUB_TOKEN='...'
curl -sS -X PATCH \
  -H "Accept: application/vnd.github+json" \
  -H "Authorization: Bearer ${GITHUB_TOKEN}" \
  https://api.github.com/repos/<owner>/<repo>/pulls/<n> \
  -d "$(jq -n --arg b "Description text.\n\n<!-- change-id: ${CID} -->\n" '{body: $b}')"
```

**Expected:** GitHub returns the PR JSON with `"body": "...<!-- change-id: chg_... -->..."`.

### 2c. Trigger a webhook (so the backend gets a fresh `pull_request` event)

Push **any commit** (even an empty one) to the PR branch:

```bash
git commit --allow-empty -m "trigger webhook" && git push
```

GitHub fires a `pull_request: synchronize` (and re-sends the `pull_request` payload that includes the **edited body** with the marker).

### 2d. Confirm the platform handed it to the Brain bus

```bash
docker logs --tail 200 backend 2>&1 | grep -Ei "fork_emit_raw_git|brain_bridge"
```

**Expected:** No `error`/`failed` lines for these. Silence is OK — the bridge is fire-and-forget; what matters is what the Brain saw next.

### 2e. Confirm the Brain extractor processed it

```bash
docker logs --tail 200 brain-extractor-stream 2>&1 | grep -Ei "handle_error|change_correlator|github_extractor" | tail -20
```

**Expected:** **No repeating** `extractor.handle_error` for `change_correlator` or `github_extractor`. (We fixed the old `MemoryView` and `pull_request.<action>` mapping bugs; if they recur, the extractor image is **stale** — rebuild with the steps in **Phase 7**.)

### 2f. Confirm the change exists via brain-api

```bash
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$CID" | jq '{id, title: .payload.title, source_system, origin: .payload.origin}'
```

**Expected:** `200`, `id` = your `$CID`, `source_system: "change_correlator"`, `origin: "propagated"` (because the marker came from the PR body, not from a `secure_intent`).

### 2g. Pull all atoms tied to that change

```bash
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/query" \
  -H 'Content-Type: application/json' \
  -d "{\"org_id\": $ORG, \"mode\": \"structured\", \"filter\": {\"change_id\": \"$CID\", \"limit\": 80}}" \
  | jq '.count, [.items[].atom | {type, id, source_system}]'
```

**Expected over time:**

- Initially **1** (just the change).
- After GitHub fires a `pull_request` payload: `decision` (from `github_extractor`).
- After PR review: `review`.
- After PR merge with `merged: true`: `merge`.

### 2h. Visualize the change graph

```bash
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$CID/graph?limit=200" \
  | jq '{change_id, nodes: (.nodes | length), edges: (.edges | length)}'
```

Or open the UI at `https://localhost/app/brain/graph`, paste `$CID`, **Enter**.

**Expected:** Node count grows from **1** to **N** as more atoms land.

---

## Phase 3 — Governance (Policy you created) → Brain

Goal: prove `BRAIN_GOVERNANCE` round-trips a verdict to atoms.

### 3a. Trigger a governance check

```bash
PJWT=$(docker exec backend python -c "import os, time, jwt; print(jwt.encode({'sub':'tester','org_id':1,'role':'admin','aud':'cognitivtrust-platform','iss':'cognitivtrust-platform','iat':int(time.time()),'exp':int(time.time())+3600}, os.environ.get('JWT_SECRET','change-me'), algorithm='HS256'))")
curl -sS -X POST "http://localhost:8000/api/v1/governance/check" \
  -H "Authorization: Bearer $PJWT" -H "Content-Type: application/json" \
  -d '{"context":{"text":"deploy postgres-brain to prod"}, "policy_pack":"default"}'
```

(Adjust path / payload to whatever your platform UI calls.)

### 3b. Confirm Brain received governance trace + ide event

```bash
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/query" \
  -H 'Content-Type: application/json' \
  -d '{"org_id":1,"mode":"structured","filter":{"type":"governance_trace","limit":20}}' | jq '.count'

curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/query" \
  -H 'Content-Type: application/json' \
  -d '{"org_id":1,"mode":"structured","filter":{"type":"ide_prompt","limit":20}}' | jq '.count'
```

**Expected:** Both counts > **0** after a few governance calls. If still **0**, see `INTEGRATIONS.md` row for governance + `BRAIN_GOVERNANCE` flag in your `.env`.

---

## Phase 4 — Project Analysis (the 2 you integrated) → Brain

Goal: prove `BRAIN_ENABLED` (always-on for PA when base flag is set) emits **per-project** atoms with a stable `change_id` per analysis run.

### 4a. Confirm `raw.pa` events arrived (counts per project)

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom {org_id:1})
   WHERE n.source_system STARTS WITH 'project_analysis'
   RETURN n.source_system AS s, count(*) AS c, head(collect(n.change_id)) AS sample_change
   ORDER BY s"
```

**Expected:** rows for each project run with a non-null `sample_change` you can reuse below as `$PA_CID`.

### 4b. Pull the change view for one project

```bash
export PA_CID=<paste sample_change here>
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$PA_CID/graph?limit=200" | jq '{nodes: (.nodes | length), edges: (.edges | length)}'

curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$PA_CID/timeline" | jq '{items_len: (.extras.timeline | length), citations: .cite_atom_ids | length}'
```

**Expected:** non-zero `nodes`, `items_len` and `citations`. Citations are the **atom ids** the assembler used — that is your provenance trail.

---

## Phase 5 — External public feeds (MITRE / NVD / OSV / CISA KEV / OWASP / GHSA / EPSS / NIST / CIS / D3FEND / CAPEC / ATLAS)

These run on **`brain-extractor-polling`** as **Celery + beat**. They write to **`org_id = 0`** (system tenant) so the same intel is shared by every CT tenant.

### 5a. List the schedule

```bash
docker exec brain-extractor-polling celery -A extractors._framework.celery_app inspect scheduled 2>&1 | head -40
```

### 5b. Force every feed to poll **now** (don’t wait for the cron)

```bash
for t in cisa_kev nvd osv ghsa epss owasp mitre_attack mitre_cwe mitre_capec mitre_atlas mitre_d3fend nist_cis; do
  docker exec brain-extractor-polling sh -c \
    "celery -A extractors._framework.celery_app call extractors.external.${t}.tasks.poll" \
    2>&1 | awk -v t=$t '{printf "%-14s task_id=%s\n", t, $0}'
done
```

Wait ~60–120s for the slow ones (CISA KEV ≈ 1500 rows, EPSS ≈ 1000).

### 5c. Confirm what wrote (success metric)

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom {org_id:0}) WITH n.source_system AS s, count(*) AS c
   RETURN s, c ORDER BY s"
```

**Expected (live, 2026-05-12 on this stack):**

| Source | Atoms | Where the data came from |
|--------|-------|---------------------------|
| `cisa_kev` | **1590** | `https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json` |
| `epss` | **1000** | FIRST.org EPSS daily CSV |
| `ghsa` | **100** | GitHub Security Advisories GraphQL |
| `mitre_atlas` | **170** | MITRE ATLAS dist YAML |
| `mitre_cwe` | **25** | MITRE CWE catalog |
| `owasp` | **10** | OWASP Top 10 2021 (static reference) |
| `cis_v8`, `nist_csf` | **17** | NIST CSF + CIS v8 (static reference) |

### 5d. Errors are surfaced — don’t hide them

```bash
docker logs --tail 500 brain-extractor-polling 2>&1 | grep -E "raised|ERROR" | tail -20
```

**Known upstream issues today (these are real failures, *not* Brain bugs):**

- **NVD** — `https://services.nvd.nist.gov/rest/json/cves/2.0` returns **404** for the dynamic `lastModStartDate/lastModEndDate` window we send. Needs the URL re-templated against current NVD 2.0 docs (and `NVD_API_KEY` set in `.env.brain` for higher rate limits).
- **OSV** — `GET /v1/vulns?limit=200` returns **404**; OSV does not expose a list endpoint. Use **`POST /v1/query`** per package, which is exactly what `backend/services/sca/osv_client.py` does for SCA. The standalone polling extractor needs to be reworked to walk a seed list.
- **MITRE D3FEND** — `https://d3fend.mitre.org/api/ontology/inference/d3fend-techniques.json` returns **404** (URL deprecated upstream).
- **MITRE ATT&CK / CAPEC** — succeed but return **0** records (the upstream STIX bundle layout changed). Treat as “feed reachable, mapper outdated”.

These are tracked in **Phase 8 (gaps)** — they don’t block the Brain’s value but are honest about what is currently grounded vs not.

### 5e. Spot-check actual content (real CVEs, not stubs)

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom {org_id:0, source_system:'cisa_kev'})
   RETURN n.id AS id, n.evidence AS desc LIMIT 5"
```

**Expected:** rows like `kev_CVE-2024-12345 | <short description>`.

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom {org_id:0, source_system:'mitre_cwe'})
   RETURN n.id AS id, n.title AS title LIMIT 5"
```

**Expected:** rows like `cwe_79 | Improper Neutralization of Input (XSS)`.

This is the **provenance layer** the assembler cites when it talks about a risk.

---

## Phase 6 — Show the Brain *uses* external intel (not just stores it)

Goal: prove `intel_overlay_linker` projects **system intel** into **per-tenant** edges when your code has matching dependencies.

### 6a. Do you have any `dependency` atoms?

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (d:Atom {type:'dependency', org_id:1}) RETURN count(d) AS n"
```

If **0**: the project_analysis_extractor must run on a real repo with a `package.json` / `requirements.txt`. See `brain/USER_TESTING.md`.

### 6b. Were any tenant deps linked to system CVEs / KEV?

```bash
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (d:Atom {type:'dependency', org_id:1})-[r:INTRODUCES_RISK]->(i:Atom)
   WHERE i.org_id = 0
   RETURN d.id AS dep, type(r) AS edge, i.id AS intel, i.source_system AS source LIMIT 25"
```

**Expected when grounded:**

```
dep                       edge              intel                  source
"dep_express_4.18.0"  "INTRODUCES_RISK"  "kev_CVE-2024-..."     "cisa_kev"
"dep_lodash_4.17.20"  "INTRODUCES_RISK"  "ghsa_GHSA-jf85-..."   "ghsa"
```

This is the answer to **“how good is the Brain?”** — every hit here is a **citable, source-attributed risk** for one of your dependencies.

### 6c. Cross-link from the API (per-tenant view)

```bash
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$PA_CID/graph?limit=300" \
  | jq '[.nodes[] | select(.type | test("threat|external_intel|known_exploited"))] | length'
```

**Expected:** > 0 once 6b returns rows.

---

## Phase 7 — When something is wrong: rebuild + force replay

A lot of the above only works if the running images contain the latest extractor / API code.

```bash
cd /Users/jimiljoshi/platform
docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml \
  build brain-api brain-extractor-stream brain-extractor-polling brain-assembler

docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml \
  up -d --force-recreate brain-api brain-extractor-stream brain-extractor-polling brain-assembler
```

Then:

- Replay external feeds: re-run **5b**.
- Replay your last GitHub PR: push any commit (`git commit --allow-empty -m "replay" && git push`) — backend re-emits to `raw.git`.

---

## Phase 8 — Honest known gaps (V1 → V1.1)

| Area | Status | Action |
|------|--------|--------|
| NVD live poll URL returns 404 | broken upstream | rebuild URL per current NVD 2.0 docs, set `NVD_API_KEY`. |
| OSV poll uses non-existent endpoint | broken | replace with `POST /v1/query` over a seed package list, or reuse `backend/services/sca/osv_client.py`. |
| MITRE D3FEND URL deprecated | broken upstream | swap to `d3fend-full-mappings.json` or remove. |
| MITRE ATT&CK / CAPEC return 0 records | mapper outdated | bundle layout changed; mapper needs an update. |
| `decisions` API previously **500** | **fixed** in this branch | wire-encoded with `wire_ready_record`. |
| `change_correlator` **MemoryView** crash | **fixed** in this branch | bytes/memoryview coerced before regex/Presidio. |
| `github_extractor` ignored real `pull_request.<action>` kinds | **fixed** in this branch | `_normalize_github_kind` maps to legacy names. |
| `change_correlator` did not emit `ChangeAtom` for propagated ids | **fixed** in this branch | now MERGE’d so list/get works. |
| `ExternalFeedExtractor` was uninstantiable (abstract `parse`) | **fixed** in this branch | concrete passthrough `parse` added. |
| Polling clients used `httpx http2=True` without `h2` package | **fixed** | http2 disabled. |
| Frontend `env.js` missing Brain keys for some envs | check | rebuild frontend; see `brain/USER_TESTING.md`. |

---

## Phase 9 — Quick reference card (paste-able)

```bash
# Health
curl -sS $BASE/health
curl -sS $BASE/ready

# Tenant atom census
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom) RETURN n.org_id AS org, n.type AS type, count(*) AS c ORDER BY org, type"

# All system intel sources
docker exec neo4j-brain cypher-shell -u neo4j -p brain-neo4j-please-change \
  "MATCH (n:Atom {org_id:0}) RETURN n.source_system AS s, count(*) AS c ORDER BY s"

# Brain-api change list / get / query / graph / timeline
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes?limit=20"
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$CID"
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$CID/graph?limit=200"
curl -sS -H "Authorization: Bearer $JWT" "$BASE/v1/changes/$CID/timeline"

# Force re-poll one feed
docker exec brain-extractor-polling \
  celery -A extractors._framework.celery_app call extractors.external.cisa_kev.tasks.poll
```

---

## What “the Brain works” means here

You should be able to answer **yes** to all of:

1. **Real PR I made on GitHub** appears as a `ChangeAtom` (`/v1/changes/<id>`) **and** as a graph node (`/v1/changes/<id>/graph`).
2. **Governance check** I ran shows up as `governance_trace` / `ide_prompt` atoms in `/v1/query`.
3. **My two analysed projects** show up under `source_system` starting with `project_analysis_*` with their own `change_id`s.
4. **External feeds** (CISA KEV, OWASP, GHSA, EPSS, MITRE CWE / ATLAS, NIST/CIS) wrote real, citable rows under `org_id=0` (proven via Cypher).
5. **`intel_overlay_linker`** has drawn at least one `INTRODUCES_RISK` edge from one of my dependency atoms to one of those system intel atoms.
6. **Assembler** strategies (`change_view`, `pr_review`, …) return non-empty `cite_atom_ids` — every claim is grounded in a real atom.

If any of those is **no**, the matching Phase above tells you exactly what to fix.
