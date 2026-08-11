# Testing All 7 Assembler Context Strategies

This guide covers end-to-end testing of every Brain assembler strategy via the Postman collection at `Brain-Context-Strategies.postman_collection.json`.

---

## 1. Generate a JWT token

The Brain API requires a valid HS256 JWT with `org_id`, `sub`, `role`, `aud`, `iss` claims.

### Option A: Use the helper script (recommended)

```bash
# Requires brain-api container running
JWT=$(bash brain/tools/print_dev_jwt.sh)
echo "$JWT"
```

### Option B: Mint manually with Python

```bash
docker exec -i brain-api python - <<'PY'
import os, time, jwt
secret = os.environ.get("BRAIN_JWT_SECRET", "change-me-to-a-real-32+byte-secret")
print(jwt.encode({
    "sub": "dev",
    "org_id": 1,
    "role": "admin",
    "aud": "cognitivtrust-platform",
    "iss": "cognitivtrust-platform",
    "iat": int(time.time()),
    "exp": int(time.time()) + 3600,
}, secret, algorithm="HS256"))
PY
```

### Option C: Use any JWT library

Claims required:

| Claim    | Value                       |
|----------|-----------------------------|
| `sub`    | any string (e.g. `"dev"`)   |
| `org_id` | `1` (integer, must be ≥ 1)  |
| `role`   | `"admin"` or `"member"`     |
| `aud`    | `"cognitivtrust-platform"`  |
| `iss`    | `"cognitivtrust-platform"`  |
| `exp`    | future Unix timestamp       |

Sign with `BRAIN_JWT_SECRET` from `.env.brain` using `HS256`.

Paste the token into the Postman environment variable `jwt_token`.

---

## 2. Discover real change_ids from the graph

Before testing strategies, find real data in your Neo4j:

1. **Import** `Brain-Context-Strategies.postman_collection.json` + `Brain-Context-Strategies.postman_environment.json` into Postman.
2. **Set** `jwt_token` in the environment.
3. **Run** `0a. List Changes` → `GET /v1/changes?limit=30`.
4. **Copy** a real `id` value (e.g. `chg_01ARZ3NDEKTSV4RRFFQ69G5FAV`) into the `change_id` environment variable.
5. **Run** `0b. Get Single Change` to verify it resolves (200 = good, 404 = wrong id or org mismatch).

If you used `make brain-seed`, the demo change `chg_8a2f` will exist. For real GitHub data, look for the most recent change_id that isn't the demo seed.

---

## 3. What each strategy tests

### `pr_review` (folder 1)

**Purpose:** PR analysis context — code atoms, past decisions, policies, external intelligence.

**`_resolve()` inputs:**

| Key            | Type       | Required | Description                                   |
|----------------|------------|----------|-----------------------------------------------|
| `repo`         | `string`   | no       | `owner/repo` format                           |
| `pr_id`        | `string`   | no       | `owner/repo#number` format                    |
| `change_id`    | `string`   | no       | Links to parent ChangeAtom for neighbor fetch  |
| `files`        | `string[]` | no       | File paths touched by the PR                   |
| `diff_summary` | `string`   | no       | Natural-language diff summary for vector search |

**Expansion:** Graph (change neighbors + code/function/dependency atoms for files + policies + external intel chains) + Vector (diff_summary embedding) + Time (recent decisions on same files, 90d window).

---

### `ide_guidance` (folder 2)

**Purpose:** Real-time IDE hook guidance — policies + threats for files being edited.

**`_resolve()` inputs:**

| Key          | Type       | Required | Description                          |
|--------------|------------|----------|--------------------------------------|
| `prompt`     | `string`   | no       | The developer's prompt/question       |
| `files`      | `string[]` | no       | Currently open/edited files           |
| `change_id`  | `string`   | no       | Active change context                 |
| `agent_kind` | `string`   | no       | `"cursor"`, `"claude_code"`, etc.     |

**Expansion:** Graph (change neighbors + file-scoped policies + recent threats in those files) + Vector (prompt embedding → similar code/function/decision/threat atoms). Budget: 4000 tokens, 500ms p95.

---

### `phase3_drift` (folder 3)

**Purpose:** Baseline-at-version-N vs. current threat drift detection.

**`_resolve()` inputs:**

| Key                   | Type     | Required | Description                            |
|-----------------------|----------|----------|----------------------------------------|
| `project_id`          | `string` | no       | Project identifier (e.g. `owner/repo`) |
| `baseline_change_id`  | `string` | no       | The "known good" baseline change       |
| `current_change_id`   | `string` | no       | The change being evaluated             |

**Expansion:** Graph only — fetches atoms linked via `INTRODUCES_RISK` from each ChangeAtom, tagged `drift_tag: "baseline"` or `"current"`. Budget: 8000 tokens.

---

### `governance` (folder 4)

**Purpose:** Governance dashboard — trace aggregation + agent-action roll-up.

**`_resolve()` inputs:**

| Key         | Type     | Required | Description                                     |
|-------------|----------|----------|-------------------------------------------------|
| `since_iso` | `string` | no       | ISO 8601 datetime (defaults to epoch if omitted) |
| `repo`      | `string` | no       | Filter to specific repo                          |
| `verdict`   | `string` | no       | Filter: `"approve"`, `"warn"`, or `"block"`      |

**Expansion:** Graph (GovernanceTraceAtoms matching filters) + Time (ChangeAtoms with linked AgentAtoms for agent-action roll-up). Budget: 4000 tokens.

---

### `slack_qa` (folder 5)

**Purpose:** Natural-language Q&A for Slack bot.

**`_resolve()` inputs:**

| Key        | Type     | Required | Description                                        |
|------------|----------|----------|----------------------------------------------------|
| `question` | `string` | no       | The user's natural-language question                |
| `intent`   | `string` | no       | `"ownership"`, `"findings"`, `"similar"`, `"why"`   |
| `subject`  | `string` | no       | File path, service name, change_id, or free text    |

**Expansion:** Graph (intent-aware: ownership → CodeAtom+PersonAtom, findings → ThreatAtom+change neighbors) + Vector (question embedding). If `intent=why` + subject is a change_id, runs GCR loop for NL narrative (requires LiteLLM). Budget: 6000 tokens, 2.2s timeout.

---

### `change_view` (folder 6)

**Purpose:** Full chronological timeline of a Change.

**`_resolve()` inputs:**

| Key         | Type     | Required | Description                            |
|-------------|----------|----------|----------------------------------------|
| `change_id` | `string` | **yes**  | The change to build a timeline for      |

**Expansion:** Graph only — fetches up to 300 change neighbors. `extras.timeline` contains sorted atom rows; `extras.readiness` contains score/band/components. Budget: 8000 tokens, 250ms p95.

---

### `agent_verify` (folder 7)

**Purpose:** 6-step deterministic agent action verification.

**`_resolve()` inputs (via context endpoint):**

| Key               | Type     | Required | Description                           |
|-------------------|----------|----------|---------------------------------------|
| `change_id`       | `string` | **yes**  | The change being acted on             |
| `agent`           | `object` | **yes**  | `{id, kind, human_in_the_loop}`       |
| `proposed_action` | `object` | **yes**  | `{kind, summary, files, ...}`         |
| `explain`         | `bool`   | no       | Enable GCR narrative (default false)  |

**Production path:** `POST /v1/changes/{change_id}/verify` — rate-limited, audit-logged, structured request body with `AgentInfo` + `ProposedAction` models.

**6 checks:** policy match, risk overlay (external intel), decision precedent (vector), plan conformance (intent drift), agent track record, human-in-the-loop. Weighted score → verdict band (approve/warn/block).

---

## 4. Expected response shape (ContextBundle)

All strategies return a `ContextBundle`:

```json
{
  "org_id": 1,
  "strategy": "pr_review",
  "items": [
    {
      "atom_id": "code:abc123",
      "type": "code",
      "summary": "Authentication middleware",
      "score": 0.85,
      "rerank_score": 0.92,
      "payload": { ... }
    }
  ],
  "provenance": [
    {
      "atom_id": "code:abc123",
      "source_system": "github_extractor",
      "confidence": 0.95,
      "snippet": "JWT validation logic in auth.py"
    }
  ],
  "extras": { },
  "tokens_used": 2048,
  "latency_ms": 342,
  "cache_hit": false,
  "degraded": false,
  "cite_atom_ids": ["code:abc123", "decision:def456"]
}
```

| Field            | Type       | Description                                                         |
|------------------|------------|---------------------------------------------------------------------|
| `items`          | `array`    | Ranked context items (atoms) with score and payload                  |
| `provenance`     | `array`    | Source attribution for each cited atom                               |
| `extras`         | `object`   | Strategy-specific data (timeline, readiness, narrative, verdict, etc.) |
| `tokens_used`    | `int`      | Estimated token budget consumed                                      |
| `latency_ms`     | `int`      | End-to-end assembler latency                                         |
| `cache_hit`      | `bool`     | Whether the result was served from cache                             |
| `degraded`       | `bool`     | Whether any expansion timed out (partial results)                    |
| `cite_atom_ids`  | `string[]` | Atom IDs that should be cited in any LLM response                    |

### Strategy-specific `extras`

| Strategy       | Notable `extras` keys                                               |
|----------------|---------------------------------------------------------------------|
| `pr_review`    | `parent_change`                                                     |
| `ide_guidance` | `parent_change`                                                     |
| `change_view`  | `timeline` (sorted atom rows), `readiness` (score/band/components)  |
| `slack_qa`     | `change`, `narrative`, `narrative_report`, `narrative_error`        |
| `agent_verify` | `verification_id`, `verdict`, `score`, `reasons`, `precedent`, `narrative` |
| `governance`   | (items include `payload.agent` for agent-action atoms)              |

---

## 5. Common errors and troubleshooting

| Error                   | Cause                                                                                 | Fix                                                                                 |
|-------------------------|---------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| **401 Unauthorized**    | Missing/expired/malformed JWT                                                         | Re-run `print_dev_jwt.sh` and update the environment variable                       |
| **401 jwt missing claims** | JWT is valid but missing `org_id`, `sub`, `aud`, or `iss`                          | Check JWT claims match the expected values above                                     |
| **404 change not found** | `change_id` doesn't exist for this `org_id`                                          | Use `GET /v1/changes` to find real IDs; verify JWT `org_id` matches                 |
| **422 Unprocessable**   | Missing required fields or wrong types                                                | Check body matches the `_resolve()` inputs exactly (field names are case-sensitive)  |
| **429 Too Many Requests** | Verify endpoint rate limit (per org_id + agent_id per minute)                       | Wait 60s, or use the `/v1/context` endpoint (no rate limit) for testing              |
| **504 assembler timeout** | Brain assembler took too long                                                       | Check `brain-assembler` container is running; increase `BRAIN_ASSEMBLER_*_TIMEOUT_MS` |
| **Empty `items`**       | No matching atoms in Neo4j for the given inputs                                       | Verify data exists: `GET /v1/changes/{id}/graph` should show nodes                  |
| **Empty `provenance`**  | Items exist but didn't pass reranking threshold                                       | Normal for small graphs; items still contain useful context                          |
| **`degraded: true`**    | One or more expansion phases timed out                                                | Partial results returned; check assembler logs for which phase timed out             |
| **`narrative_error`**   | GCR/LLM call failed (slack_qa `why` intent or agent_verify `explain`)                 | LiteLLM proxy must be running (`docker compose --profile llm up -d litellm-proxy`)  |
| **Connection refused**  | Brain API not running on expected port                                                | `docker compose -f docker-compose.yml -f brain/docker-compose.brain.yml up -d brain-api` |

### Quick health checks

```bash
# Brain API alive?
curl -s http://localhost:18080/health

# Brain assembler alive?
curl -s http://localhost:18081/health

# Mint a JWT and list changes
JWT=$(bash brain/tools/print_dev_jwt.sh)
curl -s -H "Authorization: Bearer $JWT" "http://localhost:18080/v1/changes?limit=5" | python3 -m json.tool
```

### Input field name gotchas

These are the exact field names each strategy expects — mismatches cause empty results:

| Common mistake | Correct field name | Strategy        |
|----------------|--------------------|-----------------|
| `query`        | `question`         | `slack_qa`      |
| `pr_number`    | `pr_id`            | `pr_review`     |
| `file`         | `files` (array)    | all strategies  |
| `text`         | `prompt`           | `ide_guidance`  |
| `project`      | `project_id`       | `phase3_drift`  |
| `base_change`  | `baseline_change_id` | `phase3_drift` |
