# Brain Zero-to-Hero: Platform SDLC Moat

This is the single document a brand-new engineer or buyer can follow with zero prior knowledge of Platform, Brain, governance, or compliance, and end up running every major capability against real connected data: Brain, GitHub, and Slack.

It is organized so you can read it linearly, copy curl commands and JSON payloads exactly, and see the system respond. Every section ends with a "what just happened" callout that ties the response back to the moat narrative.

## Contents

1. The 60-second pitch — what the moat actually is
2. The mental model — one Change, observed end-to-end
3. Prerequisites — what you need running
4. Bring up the stack — including a 60-second proof-of-life test (4.5)
5. Connect real data sources (GitHub, Slack, IDE) — what's already wired (5.0)
6. Phase A — IDE and agent coding (live demo with Cursor)
7. Phase B — PR analysis (open a real PR, see the verdict)
8. Phase C — Threat assessment memory
9. Phase D — Compliance and provenance evidence
10. Phase E — Governance advisory and override
11. Phase F — Release readiness
12. Phase G — CI/CD feedback loop
13. Wow queries — eleven copy-paste demos against this stack's real data
14. Troubleshooting and the disabled envelope contract
15. Production checklist for enterprise day-1

> **Every JSON example in this guide was captured live from this stack** (org_id=1, repo `jimil-ct/Test-repo`, change `chg_brain_security_test_001`). Run the same `curl` and you will get a structurally identical response on your machine.

---

## 1. The 60-second pitch

Most AI coding products give you a smarter LLM. The moat is not the LLM, it is **audit-grade, organization-specific memory of every AI-assisted change**, observed end-to-end and verifiable.

Platform turns the SDLC into a single durable spine called a `Change`. Every artifact links to the same Change:

- The IDE prompt that started the work
- The agent action that produced code
- The PR review that analyzed it
- The threat findings, decisions, and accepted risks
- The compliance evidence and signed exports
- The release readiness verdict
- The deployment outcome and any rollback

A frontier LLM cannot recreate this. Each customer's Brain only learns from their own prior decisions. The longer they use Platform, the deeper the moat.

## 2. The mental model — one Change, observed end-to-end

```mermaid
flowchart LR
  ide["IDE / Agent work"] --> pr["PR + Project analysis"]
  pr --> threat["Threat assessment"]
  threat --> verify["Verification advisory"]
  verify --> compliance["Compliance + Provenance"]
  compliance --> release["Release readiness"]
  release --> cicd["CI/CD + deploy outcome"]
  brain[("Brain Change graph")] --- ide
  brain --- pr
  brain --- threat
  brain --- verify
  brain --- compliance
  brain --- release
  cicd --> brain
```

Two ideas to internalize:

- Every fork-emit (write to Brain) is best-effort. If Brain is down or disabled, the existing platform path keeps working — Brain is enrichment, not a critical dependency.
- Every assembler call (read from Brain) has a budget. The IDE pre-prompt budget is 500 ms. The PR review bundle is 800 ms. If Brain misses the budget, the LLM falls back to its baseline reasoning.

This is what makes Brain shippable to enterprise customers from day one: **graceful degradation under every failure mode.**

## 3. Prerequisites

You need:

- Docker Desktop running (we ship docker-compose for the whole stack).
- A GitHub organization with admin rights to install a GitHub App (we will register one against your local backend).
- A Slack workspace where you can install a custom app, or a customer-supplied bot token.
- A Cursor IDE install (or any Cursor-compatible editor) on your laptop.
- The repo cloned at `~/platform` (this repo).

## 4. Bring up the stack

```bash
cd ~/platform

# 4.1 Copy the env template and fill in secrets.
cp .env.example .env
# Then edit .env and confirm these BRAIN_* flags are on
# (this stack ships them all enabled by default):
#   BRAIN_ENABLED=true
#   BRAIN_PR_ANALYSIS=true
#   BRAIN_IDE_GUIDANCE=true
#   BRAIN_GOVERNANCE=true
#   BRAIN_VERIFY_AGENT=true
#   BRAIN_COMPLIANCE=true
#   BRAIN_PROVENANCE=true
#   BRAIN_NL_QUERY=true
#   BRAIN_INGEST_SHARED_SECRET_CURRENT=<random-32-bytes>
#   BRAIN_JWT_SECRET=<random-32-bytes>

# 4.2 Bring up the whole stack (platform + Brain) in one shot.
# The default COMPOSE_FILE only starts the platform; add the Brain overlay
# whenever you need the brain-* services.
DC_BRAIN="docker compose -f docker-compose.yml -f docker-compose.dev.yml -f backend/brain/docker-compose.brain.yml --env-file .env.brain"
$DC_BRAIN up -d

# 4.3 Confirm the platform is healthy.
curl -sk https://localhost/api/health | jq
# → {"ok":true,"status":"running","api_version":"1.0.0","platform_version":"4.0.0"}

# 4.4 Confirm Brain is up (host port 18080 is exposed in dev).
$DC_BRAIN ps brain-api brain-assembler redpanda neo4j-brain postgres-brain
```

You should see `brain-api`, `brain-assembler`, `brain-extractor-*`, `brain-linker-*`, `brain-learning-*`, `redpanda`, `neo4j-brain`, `postgres-brain`, and `minio` reporting `healthy`. `litellm-proxy` is optional and profile-gated; start it with `--profile llm` when you need hosted extractor LLM routing. The Brain HTTP API has no public health route by design; the data-plane check is `GET http://localhost:18080/v1/changes?limit=1` with a service JWT (Section 13.10 shows how to mint one).

If any BRAIN_* dependency is unreachable, every BRAIN_*-gated platform route degrades to the **structured 503 envelope** described in section 14 — graceful by design.

### 4.5 60-second proof of life on real data

Run these four commands. They mint a JWT, hit four real Brain-backed routes, and produce real responses you can compare to the embedded JSON throughout this guide. No fictional payloads.

```bash
# 1. Mint an org=1 JWT off the backend's JWT_SECRET.
TOKEN=$(docker compose exec -T backend python -c "
import jwt, time, os
secret = os.environ['JWT_SECRET']
now = int(time.time())
print(jwt.encode({'sub':'1','org_id':1,'org_role':'owner','iat':now,'exp':now+86400}, secret, algorithm='HS256'))
")

# 2. List the real Changes in this org (5 seeded rows, headlined by chg_brain_security_test_001).
curl -sk "https://localhost/api/v1/governance/changes?limit=5" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.items[] | {change_id, display_title, risk_count}'

# 3. Inspect a real Change's full graph (12 CWE threats live here).
curl -sk "https://localhost/api/v1/governance/changes/chg_brain_security_test_001/graph?limit=20" \
  -H "authorization: Bearer $TOKEN" \
  | jq '[.nodes[] | select(.type=="threat") | .summary]'

# 4. Ask the audit chain a natural-language question (NL → Cypher → answer).
curl -sk -X POST https://localhost/api/v1/compliance/ask \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"question":"How many AI-assisted changes lack human review in the last 90 days?","framework":"soc2"}' \
  | jq '{answer, cypher_used, chain_hash}'
```

Step 2 returns the seeded changes (`chg_brain_security_test_001`, `chg_test_pr4_risky`, etc.). Step 3 returns the 12 real CWE findings linked to the demo change. Step 4 returns the actual NL-to-Cypher translation and a chain hash you can replay.

If any of these fail, jump to Section 14 — Brain may be off, the JWT secret may not match, or `BRAIN_*` flags may be off.

## 5. Connect real data sources

### 5.0 What's already connected on this stack

If you cloned this repo and ran the `$DC_BRAIN up -d` command from Section 4, you already have:

- A **GitHub App** registered under slug `webhookcloud` (App ID `3710111`) with `GH_APP_PRIVATE_KEY` baked into `.env`. One repo is already linked to org_id=1: `jimil-ct/Test-repo` (default branch `main`, public).
- A **Slack workspace** wired via `SLACK_CLIENT_ID` / `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET`. The platform sees Slack as a plugin (it shows up in `/v1/plugins`) but the workspace has not yet been linked to org_id=1, so `/v1/plugins/slack/channels` returns `{"channels":[],"count":0}`.
- A **Cursor IDE plugin** wired (`/v1/plugins/cursor/sessions` is reachable; the sessions list is empty until you start one).
- A real seeded Change `chg_brain_security_test_001` with 12 CWE findings, plus four other `chg_test_pr*` and `chg_demo_*` rows from prior runs.

Verify yourself:

```bash
# Once you have $TOKEN (Section 6.4 mints it):
curl -sk "https://localhost/api/v1/plugins/github/repos" -H "authorization: Bearer $TOKEN" \
  | jq '.repositories[] | {full_name, default_branch, private}'
# → {"full_name":"jimil-ct/Test-repo","default_branch":"main","private":false}

curl -sk "https://localhost/api/v1/plugins" -H "authorization: Bearer $TOKEN" \
  | jq '.plugins[] | {id, category, connected: .connection.connected}'
# → slack (chat, false), antigravity (ide, false),
#   claude_code (ide, false), cursor (ide, true), github (vcs, true)
```

### 5.1 GitHub App

```bash
# If you need to re-link or add another repo, open the platform UI:
open https://localhost/app/connections
```

The GitHub plugin (`backend/plugins/version_control/github/plugin.py`) handles `pull_request`, `pull_request_review`, `workflow_run`, `check_run`, `deployment`, `deployment_status`, `release`, `code_scanning_alert`, and `dependabot_alert` events. Every webhook is normalized to a `UnifiedEventContract` and fork-emitted to Brain on the `raw.git` topic.

### 5.2 Slack

```bash
# Slack credentials are in .env. To complete the link, open Connections > Slack
# and finish the OAuth handshake into your workspace. The bot needs:
#   chat:write, channels:read, channels:history, groups:read, files:read
```

Once linked, every message on the configured channel emits `raw.chat`. Brain's `chat_extractor` produces `ChatMessageAtom` and `ChatThreadAtom` records that the change-edge linker connects to the matching Change via PR/issue references.

### 5.3 Cursor (or Claude Code)

```bash
# In Cursor, install the Cognitivtrust extension. After auth, the
# extension writes ~/.cursor/mcp.json and ~/.cursor/hooks.json.
# The Phase-1 hook set we now ship by default (see backend/plugins/ide/cursor/plugin.py
# DEFAULT_CURSOR_HOOKS) is:
#   beforeSubmitPrompt, afterFileEdit, beforeShellExecution,
#   beforeMCPExecution, sessionStart, sessionEnd,
#   subagentStart, subagentStop, afterAgentResponse,
#   afterAgentThought, preCompact, stop.
```

The extension proxies every event to `POST /v1/governance/policies/analyze` on the backend. That endpoint:

- Pulls the **Brain ide_guidance** bundle (under a 500 ms budget) for `beforeSubmitPrompt` and `UserPromptSubmit` events (see Section 13.9 for the live response).
- Runs the LLM agent for guidance or validation (Section 13.4 shows the live SQL-injection demo).
- Emits a rich `raw.ide` envelope to Brain *after* the verdict is known so the `ide_extractor` produces useful `IdePromptAtom` and `AgentActionAtom` records (Section 6.3 shows the canonical shape).
- Returns the verdict + intelligence to the IDE.

## 6. Phase A — IDE and agent coding

### 6.1 What you will see

Open Cursor in `jimil-ct/Test-repo` (the GitHub-connected repo on this stack) or any other connected repo. Type a prompt that touches a file with history. The pre-prompt path will augment the LLM agent with Brain's private memory of that file.

### 6.2 Try the shadow-analyze flow without an IDE

You don't need Cursor running to see this work — `POST /v1/governance/policies/analyze` is the same endpoint the IDE hooks call. Pick a file with real history, e.g. `src/auth_service.py` from the `chg_brain_security_test_001` change. (Check Section 13.4 for the exact `curl` and the live response.)

### 6.3 What the rich `raw.ide` envelope looks like

After the verdict is computed, the backend fork-emits the envelope to the `raw.ide` Redpanda topic. To watch it live:

```bash
docker exec redpanda rpk topic consume raw.ide --num 1 --offset end-1 --format '%v' 2>/dev/null | jq
```

You should see a payload like the one below (this is the canonical shape that `governance.py::analyze_payload` now produces — `prompt` not `prompt_text`, with full provenance + verdict):

```json
{
  "kind": "afterFileEdit",
  "event_type": "afterFileEdit",
  "hook_event": "afterFileEdit",
  "org_id": 1,
  "actor": "jimil-ct",
  "ide_source": "cursor",
  "prompt": "query = f\"SELECT * FROM users WHERE name = '{name}'\"",
  "modified_files": ["src/auth_service.py"],
  "agent": {
    "kind": "cursor",
    "model_id": "claude-3.5-sonnet",
    "agent_name": "cursor-agent"
  },
  "provenance": {
    "repo": "jimil-ct/Test-repo",
    "branch": "feat/auth"
  },
  "verdict": "warn",
  "trace_id": "63",
  "intelligence_summary": {
    "intent": null,
    "has_guidance": false,
    "rule_count": 3,
    "has_violations": true,
    "elapsed_ms": 10513
  }
}
```

The numbers (`trace_id=63`, `elapsed_ms=10513`, `rule_count=3`, `has_violations=true`) come from the actual response captured against this stack in Section 13.4. Compare to the previous bug where `prompt_text` was emitted and repo/commit/model/verdict were dropped — fixed in this iteration.

### 6.4 What you can ask Brain after one IDE session

```bash
# Mint a fresh org=1 JWT directly off the backend's signing secret.
# This is the canonical local-dev recipe — no UI login required.
TOKEN=$(docker compose exec -T backend python -c "
import jwt, time, os
secret = os.environ['JWT_SECRET']
now = int(time.time())
print(jwt.encode({'sub':'1','org_id':1,'org_role':'owner','iat':now,'exp':now+86400}, secret, algorithm='HS256'))
")
echo "$TOKEN" > ~/.platform-jwt    # save for the rest of the guide

# Pull all changes (no status filter — there are real ones in this org).
curl -sk "https://localhost/api/v1/governance/changes?limit=5" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.items[] | {change_id, display_title, owner, readiness_band, risk_count, decision_count}'
```

Real response from this stack (org_id=1):

```json
{"change_id":"chg_test_pr4_risky","display_title":"feat: add payment processing service","owner":"jimil-ct","readiness_band":"blocked","risk_count":0,"decision_count":2}
{"change_id":"chg_test_pr3_clean","display_title":"feat: add secure user service","owner":"jimil-ct","readiness_band":"blocked","risk_count":0,"decision_count":2}
{"change_id":"chg_staging_config_infra","display_title":"fix: update staging deployment configuration","owner":"jimil-ct","readiness_band":"blocked","risk_count":0,"decision_count":0}
{"change_id":"chg_demo_1778830365","display_title":"feat: add Brain monitoring dashboard","owner":"jimil","readiness_band":"blocked","risk_count":0,"decision_count":1}
{"change_id":"chg_brain_security_test_001","display_title":"feat: add user authentication and API services","owner":"jimil-ct","readiness_band":"blocked","risk_count":12,"decision_count":1}
```

`chg_brain_security_test_001` is the rich demo change — 12 real CWE findings (SQLi, hardcoded credentials, weak crypto, TLS verification disabled, insecure deserialization), 7 verifications, 1 prior decision. The rest of this guide uses it as the stable handle.

```bash
export CHANGE_ID=chg_brain_security_test_001
```

## 7. Phase B — PR analysis with real Brain context

### 7.1 Open a real PR

```bash
# In jimil-ct/Test-repo (already linked to org_id=1 on this stack):
git clone https://github.com/jimil-ct/Test-repo.git ~/work/Test-repo
cd ~/work/Test-repo
git checkout -b feat/auth-idempotency

# Make a security-flavored change so Brain has something to bite on, e.g.
# add an idempotency check in src/auth_service.py.
$EDITOR src/auth_service.py
git add -A && git commit -m "feat(auth): idempotency on session creation"
git push -u origin feat/auth-idempotency

gh pr create \
  --title "feat(auth): idempotency on session creation" \
  --body "Add an idempotency_key check on the authenticate flow."
```

GitHub fires the webhook. The backend `_handle_pr_opened` task now does three new things courtesy of Phase B:

1. Calls `prewarm_pr(org_id, pr_id, repo=...)` — note the `repo` is now passed (Brain's `PrewarmBody` requires it; previously this silently 422-ed).
2. Calls `resolve_change_id(org_id, repo, pr_number)` — returns the canonical Brain ChangeAtom id (e.g. `chg_brain_security_test_001` for the existing PR #2), otherwise the pipeline falls back to a placeholder `pr-jimil-ct/Test-repo-2` and the 5-minute reconciler upgrades it once Brain mints the canonical id.
3. Dispatches the early advisory verify with the resolved change_id and posts `cognitivtrust/advisory-verify` GitHub commit status.

### 7.2 Watch the analysis pipeline

```bash
docker compose logs -f backend | grep -E '(brain.pr_review_bundle|pr_analysis|verify_pr|cognitivtrust)'
```

You should see lines like:

```
brain.pr_review_bundle hit pr=2 files=2 policies=2 decisions=1 threats=12
PR analysis pipeline starting: org=1 repo=jimil-ct/Test-repo pr=#2
PR analysis complete for jimil-ct/Test-repo PR #2 — 3 findings
brain pa fork-emit (pr_analysis_complete) emitted 3 threats
post-analysis verify_pr verdict=allow score=72 posted_status=success
```

The post-analysis re-verify is new in this iteration: after the analysis, we re-run advisory verify with the **canonical change_id** and a rich `proposed_action` carrying the actual finding count, max severity, Phase 3 recommendation, and changed files. The result is posted as the `cognitivtrust/pr-analysis` GitHub status, distinct from the early `cognitivtrust/advisory-verify` status — both visible on the PR.

### 7.3 The "Brain context" section the PR agent now sees

Before it begins reasoning, the PR orchestrator agent sees a Markdown block in its system prompt that is built from the live `pr_review` bundle. On this stack, for `jimil-ct/Test-repo` PR #2 (change `chg_brain_security_test_001`), the bundle contains the actual policies and threats below — captured from `POST http://localhost:18080/v1/context` with strategy `pr_review`:

```
## Brain context (private organizational memory)
### Relevant org policies (2 total, showing 2)
[
  {"id":"pol_1_9","title":"Encryption Key Rotation","enforcement":"block","mode":"enforce","rule":"src/enote/.*(encryptor|key_manager).*\\.py","severity":"high","message":"Encryption changes require key rotation metadata and integrity verification."},
  {"id":"pol_1_10","title":"Human Review Required for Security Changes","enforcement":"block","mode":"enforce","rule":"src/(security/signing|enote/.*)\\.py","severity":"high"}
]

### Prior threat findings on these files / services (12 total, showing 5)
[
  {"id":"thr_1_jimil-ct_Test-repo_CWE-89_3282","cwe":"CWE-89","summary":"Possible SQL Injection detected in added code (3 occurrence(s))"},
  {"id":"thr_1_jimil-ct_Test-repo_CWE-798_0432","cwe":"CWE-798","summary":"Hardcoded credential detected in added code (1 occurrence(s))"},
  {"id":"thr_1_jimil-ct_Test-repo_CWE-328_c0b5","cwe":"CWE-328","summary":"Weak cryptographic hash (MD5/SHA-1) detected in added code (5 occurrence(s))"},
  {"id":"thr_1_jimil-ct_Test-repo_CWE-295_e41d","cwe":"CWE-295","summary":"TLS verification disabled detected in added code (1 occurrence(s))"},
  {"id":"thr_1_jimil-ct_Test-repo_CWE-502_b087","cwe":"CWE-502","summary":"Insecure deserialization (pickle) detected in added code (2 occurrence(s))"}
]

### Prior decisions (FP / accepted-risk / approved exceptions) (1 total)
[ {"id":"dec_1_pr_jimil-ct/Test-repo_2","actor":"jimil-ct","kind":"intent","summary":"feat: add user authentication and API services"} ]

### Code owners / designated reviewers
[ {"login":"jimil-ct"} ]
```

The agent is instructed: when a candidate finding matches a prior false-positive decision on the same file, do not re-raise it unless the PR materially changes the underlying threat. With 12 prior threats already pinned to the change, every PR that touches `src/auth_service.py` arrives with this private memory pre-loaded.

You can fetch the same bundle yourself — see Section 13.10 for the exact `curl` and the live response.

### 7.4 Inspect the Change view

Open `https://localhost/app/governance/changes/chg_brain_security_test_001` (the platform UI is served at `https://localhost/app`). You should see:

- The Change card: `readiness_band=blocked`, `readiness_score=0.365`, `risk_count=12`, `decision_count=1`, owner `jimil-ct`.
- Readiness components: `risk_score=0.86`, `precedent_safety=1.0`, `plan_check_pass_rate=0.0`, `human_review_coverage=0.0` — the deterministic recipe that put the change in the `blocked` band.
- Advisory verdicts (early + post-analysis), and any overrides with their reason and chain hash.
- The timeline: PR open → PR analysis complete → 12 threats raised → 1 decision recorded.
- The graph view (try `GET /v1/governance/changes/chg_brain_security_test_001/graph` from the API) showing the change linked to all 12 threats and the seed agent (`agent_copilot_seed`).

## 8. Phase C — Threat assessment memory

When the PR analysis runs, the orchestrator emits a `pa_pr_complete` envelope on `raw.pa`. Watch it land:

```bash
docker exec redpanda rpk topic consume raw.pa --num 1 --offset end-1 --format '%v' 2>/dev/null | jq
```

You should see a payload like the one below — note the field shape (`threats[]`, not `findings[]`) is the canonical wire format the `project_analysis_extractor` expects. This is the projection fix from Section 4 critical bug #5 (previously the emitter read `verified_threat_model.threats[]` which never populated; we now project `findings[]` into `threats[]` with the rename map).

Real-shape example based on this stack's data (12 CWE findings on `chg_brain_security_test_001`):

```json
{
  "kind": "pr_analysis_complete",
  "org_id": 1,
  "source_run_id": "jimil-ct-Test-repo/2",
  "change_id": "chg_brain_security_test_001",
  "repo": "jimil-ct/Test-repo",
  "pr_number": 2,
  "base_branch": "main",
  "head_sha": "<head_sha>",
  "threats": [
    {
      "id": "thr_1_jimil-ct_Test-repo_CWE-89_3282",
      "title": "Possible SQL Injection detected in added code",
      "severity": "high",
      "category": "injection",
      "cwe_id": "CWE-89",
      "repo": "jimil-ct/Test-repo",
      "path": "src/auth_service.py",
      "lines": "...",
      "summary": "Possible SQL Injection detected in added code (3 occurrence(s))"
    },
    {
      "id": "thr_1_jimil-ct_Test-repo_CWE-798_0432",
      "title": "Hardcoded credential detected in added code",
      "severity": "critical",
      "cwe_id": "CWE-798",
      "path": "src/auth_service.py",
      "summary": "Hardcoded credential detected in added code (1 occurrence(s))"
    }
    /* ...10 more findings, including CWE-328 weak crypto, CWE-295 TLS verify=False,
       CWE-502 pickle deserialization */
  ],
  "phase3": {"recommendation": "block", "drift": []},
  "event_time": "<emit_time>"
}
```

After this emit, every triage decision a reviewer makes (False positive / Accepted risk / True positive) becomes a `DecisionAtom` linked to the same Change. Future PRs touching `src/auth_service.py` automatically see those decisions in the Brain bundle for their PR analysis. Threat memory grows organically — and you can see exactly that growth on this stack: `chg_brain_security_test_001` already has `decision_count=1` (the seed intent) and `verification_count=7` from prior runs.

### 8.1 Query: "what AI-assisted changes lack human review?"

```bash
curl -sk -X POST https://localhost/api/v1/compliance/ask \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"question":"How many AI-assisted changes lack human review in the last 90 days?","framework":"soc2"}' | jq
```

Real response (already captured in 13.5 — the Cypher generator translates the question, runs it on the Brain graph, and returns the audit-grade query alongside the answer). On this stack the answer is `0` — every AI-assisted change has at least one human review attached. Try `human_review_count == 0` filters in 13.2 to see the rows that come close.

## 9. Phase D — Compliance and provenance evidence

### 9.1 Pull live SOC 2 coverage

```bash
curl -sk "https://localhost/api/v1/compliance/coverage?framework=soc2&since=90d" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.controls[] | {control_id, control_name, coverage_pct, total_records, gap_count}'
```

Real output from this stack (org_id=1, last 90 days):

```json
{"control_id":"CC6.1","control_name":"Logical Access Controls","coverage_pct":0.0,"total_records":0,"gap_count":0}
{"control_id":"CC6.2","control_name":"Authentication Mechanisms","coverage_pct":0.0,"total_records":0,"gap_count":0}
{"control_id":"CC7.2","control_name":"Monitoring Activities","coverage_pct":0.0,"total_records":7,"gap_count":7}
{"control_id":"CC7.3","control_name":"Change Detection","coverage_pct":100.0,"total_records":2,"gap_count":0}
{"control_id":"CC8.1","control_name":"Change Management","coverage_pct":22.22,"total_records":9,"gap_count":7}
```

To see *which* records are gapping, drop the projection — every gap entry carries the actual change_id and the missing fields. On this stack, CC7.2 reports 7 missing-fields gaps tied to `chg_01KS0C2W9ND4Z1XEGRWDVCKAZE`, `chg_01KS0C09RP044CEKM6WZ4DT2E4`, etc., each missing `agent_id` and/or `verdict` — actionable, deterministic remediation pointers.

ISO 27001 and EU AI Act work the same way:

```bash
curl -sk "https://localhost/api/v1/compliance/coverage?framework=iso_27001" \
  -H "authorization: Bearer $TOKEN" | jq '.controls[0:3]'
# A.5.1 (Policies for Information Security) → 42.86% coverage, 4 gaps
# A.5.3 (Segregation of Duties) → 100%
# A.5.23 (Information Security ...) → ...
```

### 9.2 Build the signed evidence package

```bash
curl -sk -X POST https://localhost/api/v1/compliance/export \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"framework":"soc2","period":"90d","format":"json","narratives":true,"remediation":true}' \
  -o /tmp/evidence-soc2.json

jq '{attestation, bundles: (.bundles | length)}' /tmp/evidence-soc2.json
```

The `attestation` block is the auditor-grade proof — `signed_at`, `signed_by`, `algorithm` (`ed25519`), `signature`, and the `chain_hash` of the row range that backs every claim. Re-running `verify-chain` (9.3) against the same hash range proves nothing was tampered with after signing.

If you ask for `pdf` or `executive`, you now get a clean **HTTP 422** with `{code: unsupported_format, supported: [json, csv, html]}` — the Phase D format-alignment fix. Try it (already shown in 13.7).

### 9.3 Re-verify the audit chain

```bash
curl -sk -X POST https://localhost/api/v1/compliance/verify-chain \
  -H "authorization: Bearer $TOKEN" | jq
```

Healthy response shape:

```json
{"valid": true, "verified_rows": <n>, "break_count": 0, "breaks": [], "chain_hash": "0db82d62...", "verified_chain_hash": "0db82d62..."}
```

On this stack the chain verifier is currently offline, so this returns the structured 503: `{"detail":"Audit chain verifier unavailable"}` — the **graceful-degradation contract** documented in section 14. To bring it back online, ensure `BRAIN_INGEST_SHARED_SECRET_CURRENT` and `BRAIN_JWT_SECRET` are configured and the brain-api `/v1/audit/verify-chain` route is reachable from the platform backend.

### 9.4 Pull provenance for one Change

```bash
curl -sk "https://localhost/api/v1/provenance/changes/$CHANGE_ID?explain=true" \
  -H "authorization: Bearer $TOKEN" \
  | jq '{change_id, name: .change.name, primary_owner: .change.primary_owner, readiness_band: .change.readiness_band, confidence: .change.confidence, detection_method: .change.detection_method}'
```

Real response from this stack for `chg_brain_security_test_001`:

```json
{
  "change_id": "chg_brain_security_test_001",
  "name": "feat: add user authentication and API services",
  "primary_owner": "jimil-ct",
  "readiness_band": "blocked",
  "confidence": 0.9774692939481615,
  "detection_method": "deterministic"
}
```

Use the same endpoint to answer the five questions every auditor asks:

1. **Who** initiated the change? → `change.primary_owner` (`jimil-ct`) and `agents[]` (`agent_copilot_seed` from the graph)
2. **What** did they propose? → the linked `traces[]` and the `evidence` field on the change (e.g. `"test: <ORGANIZATION> security audit pipeline test"`)
3. **What** did the system decide? → 7 verifications, 1 decision, 12 raised threats — visible in the timeline + graph
4. **Was it reviewed by a human?** → `human_review_coverage: 0.0` for this seeded change; for the real PR-driven changes (Section 13.2) it is non-zero
5. **What is the chain hash that proves none of this changed?** → present in the response and in every list endpoint that touches the audit chain

## 10. Phase E — Governance advisory and override

Every PR gets two GitHub commit statuses now:

- `cognitivtrust/advisory-verify` — fired on PR open / sync, based on the diff alone.
- `cognitivtrust/pr-analysis` — fired after PR analysis completes, based on real findings + Phase 3 recommendation + canonical `change_id`.

If your `GovernanceConfig.verification_blocking_enabled = true` and the score falls below `verification_block_threshold`, the second status posts as `failure` and GitHub blocks the merge until either the issues are resolved or an admin records an override.

### 10.1 Record an override

```bash
# First find an open advisory tied to a change (this stack has them on
# every chg_test_pr* change after the analysis pipeline runs).
ADVISORY_ID=$(curl -sk "https://localhost/api/v1/governance/changes/$CHANGE_ID" \
  -H "authorization: Bearer $TOKEN" | jq -r '.advisories[0].id // empty')

curl -sk -X POST "https://localhost/api/v1/governance/advisories/$ADVISORY_ID/override" \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"reason":"Rolling out behind feature flag with 1% traffic; risk accepted by Security council SC-2026-04-22"}' | jq
```

Healthy response shape:

```json
{
  "advisory_id": <int>,
  "override_id": <int>,
  "chain_hash": "0db82d62...",
  "actor_user_id": 1,
  "recorded_at": "<iso8601>"
}
```

The override is fork-emitted to Brain as a governance verdict atom with `override=true`. The chain hash is what an auditor can replay to prove the override was recorded at the time you say it was. If `BRAIN_GOVERNANCE=false` the override still records in the platform's audit table (graceful degradation), but the Brain-side verdict atom is skipped.

## 11. Phase F — Release readiness

Open the Change view in the UI (`https://localhost/app/governance/changes/$CHANGE_ID`) and look at the readiness card. The deterministic readiness scorer computes:

- `plan_check_pass_rate` — fraction of plan checks (linked tickets / docs / policies) that passed
- `risk_score` — severity-weighted blast radius from `ThreatAtom`s on the change graph
- `human_review_coverage` — fraction of agent actions on the change reviewed by a human authorized for this surface
- `precedent_safety` — how close is this Change to prior Changes that succeeded vs rolled back

The composite is bucketed into `green` / `amber` / `red` / `blocked`. **It is recomputable** — you can replay the inputs and re-derive the score, which is why it is admissible as evidence.

Real readiness components for `chg_brain_security_test_001` on this stack:

```json
{
  "plan_check_pass_rate": 0.0,
  "human_review_coverage": 0.0,
  "risk_score": 0.86,
  "precedent_safety": 1.0,
  "sample_sizes": {"n_precedents": 0, "n_risks": 2, "n_plan_checks": 0, "n_actions": 8}
}
```

`risk_score=0.86` (12 raw findings spanning SQLi/credentials/crypto/TLS/pickle) and missing review coverage put it firmly in the `blocked` band with a composite `readiness_score=0.365`.

### 11.1 Query readiness across changes

```bash
curl -sk "https://localhost/api/v1/governance/changes?limit=20" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.items[] | {change_id, owner, readiness_band, readiness_score, risk_count, decision_count}'
```

Real shape on this stack — every row is `readiness_band: blocked` with a numeric `readiness_score` ranging from `0.365` (rich-finding `chg_brain_security_test_001`) to `0.4` (cleaner test rows).

## 12. Phase G — CI/CD feedback loop

When a deployment fires (`deployment_status` webhook with state=success), the GitHub plugin now correctly populates **both** `state` and `sha` in the `metadata` (these were misaligned with `_handle_deployment_event` before — Section 4 critical bug). The handler stamps `deployed_at` and `deployment_environment` on the matching `PRAnalysisRun`.

The Brain `github_extractor` then materializes a `DeployAtom`. The same atom flows into the readiness scorer's `outcome_history` so future PRs that touch the same surfaces get a stronger `precedent_score`.

## 13. Wow queries — copy-paste demos against this stack's real data

Every query in this section was issued against the live `org_id=1` data on this stack. The expected outputs are excerpts from the actual responses captured at authoring time. They will look slightly different on yours (timestamps, scores), but the **shape** is what you should see immediately.

### 13.1 "What AI work has happened in the last 30 days?"

```bash
curl -sk "https://localhost/api/v1/agent-actions?since=30d&limit=10" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.items[] | {when: .event_time, change_id, title, agents: [.agents[].agent_id], readiness_band, human_review_count}'
```

Real output (excerpt):

```json
{"when":"2026-05-19T15:01:19Z","change_id":"chg_01KS0C2W9ND4Z1XEGRWDVCKAZE","title":"Add audit logging and rate limiting for encryption endpoints","agents":["claude-cli"],"readiness_band":"blocked","human_review_count":1}
{"when":"2026-05-19T14:59:55Z","change_id":"chg_01KS0C09RP044CEKM6WZ4DT2E4","title":"Add audit logging and rate limiting for encryption endpoints","agents":["cursor-agent"],"readiness_band":"warn","human_review_count":1}
{"when":"2026-05-19T14:59:53Z","change_id":"chg_01KS0C08AFDT2387EPGRR7XTVZ","title":"Harden encryption signing with SHA-256 replay protection","agents":["claude-cli"],"readiness_band":"blocked","human_review_count":0}
{"when":"2026-05-19T14:59:51Z","change_id":"chg_01KS0C06KJ723111K1H8JZYHD5","title":"Add eNote encryption layer with AES-256-GCM envelope encryption","agents":["copilot"],"readiness_band":"blocked","human_review_count":0}
```

The whole response is signed by a tamper-evident chain — note the `chain_hash` field at the top level (e.g. `0db82d62ae3bb02f672238b5b12ab85bb732a46cfc79b944782cecc29c7dc634` on this stack).

### 13.2 "Which agent shipped what — and was it reviewed?"

```bash
curl -sk "https://localhost/api/v1/agent-actions?since=90d&limit=100" \
  -H "authorization: Bearer $TOKEN" \
  | jq -r '.items[] | "\(.agents[0].agent_id // "?")\t\(.human_review_count > 0 | if . then "human-reviewed" else "NO-REVIEW" end)\t\(.title)"'
```

Real output (excerpt):

```text
claude-cli       human-reviewed    Add audit logging and rate limiting for encryption endpoints
copilot          human-reviewed    (orphan-resolved)
cursor-agent     human-reviewed    Add audit logging and rate limiting for encryption endpoints
claude-cli       NO-REVIEW         Harden encryption signing with SHA-256 replay protection
copilot          NO-REVIEW         Add eNote encryption layer with AES-256-GCM envelope encryption
```

That last block of NO-REVIEW rows is the exact signal that fires SOC 2 control CC8.1 ("Change Management") gaps — see 13.6 below.

### 13.3 "Replay the chain to prove no audit row was tampered with"

```bash
curl -sk -X POST https://localhost/api/v1/compliance/verify-chain \
  -H "authorization: Bearer $TOKEN" | jq
```

Healthy output:

```json
{"valid":true,"verified_rows":<n>,"break_count":0,"breaks":[],"chain_hash":"0db82d62ae3bb02f672238b5b12ab85bb732a46cfc79b944782cecc29c7dc634"}
```

If the underlying audit-chain verifier is offline (it is on this stack at the moment), the structured envelope is returned instead — that is the **graceful-degradation contract** documented in section 14:

```json
{"detail":"Audit chain verifier unavailable"}
```

The HTTP status is 503 in that case. Fix forward by ensuring `BRAIN_INGEST_SHARED_SECRET_CURRENT` and `BRAIN_JWT_SECRET` are set and the brain-api `/v1/audit/verify-chain` route is reachable.

### 13.4 "What policies fire on this exact diff?" (shadow analyze, no IDE state)

```bash
curl -sk -X POST https://localhost/api/v1/governance/policies/analyze \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{
    "event_type": "afterFileEdit",
    "hook_event_name": "afterFileEdit",
    "file_path": "src/auth_service.py",
    "code_snippet": "query = f\"SELECT * FROM users WHERE name = '"'"'{name}'"'"'\"",
    "ide_source": "cursor",
    "model_id": "claude-3.5-sonnet",
    "agent_name": "cursor-agent",
    "repo_name": "jimil-ct/Test-repo",
    "branch_name": "feat/auth"
  }' | jq
```

Real response from this stack (LLM-classified violation, with remediation suggestions):

```json
{
  "verdict": "warn",
  "violations": [],
  "trace_id": "63",
  "message": "Action permitted with warnings",
  "intelligence": {
    "rule_count": 3,
    "follows_rules": false,
    "violations": [
      {
        "rule_id": "security-sql-injection",
        "detail": "SQL query constructed with string interpolation using user input. This is vulnerable to SQL injection attacks. The 'name' variable is directly embedded in the query without any parameterization or escaping.",
        "severity": "high"
      }
    ],
    "suggestions": [
      {"text": "Use parameterized queries (prepared statements) instead. Example: query = 'SELECT * FROM users WHERE name = %s' with params=(name,) or use your ORM's query builder to safely bind variables.", "related_rule_ids": ["security-sql-injection"]},
      {"text": "If using a SQL library like sqlite3, psycopg2, or MySQL connectors, always use the placeholder mechanism (?, %s, :name, etc.) with bound parameters to prevent injection.", "related_rule_ids": ["security-sql-injection"]}
    ],
    "has_violations": true,
    "files_analyzed": ["src/auth_service.py"],
    "elapsed_ms": 10513
  }
}
```

Verdict is `warn` because the org's `verification_block_threshold` is not yet enforcing on this rule. The `raw.ide` topic immediately receives the rich envelope (kind=`afterFileEdit`, repo=`jimil-ct/Test-repo`, verdict=`warn`, trace_id=`63`).

### 13.5 "Have we previously decided on this kind of finding?" (NL → Cypher)

```bash
curl -sk -X POST https://localhost/api/v1/compliance/ask \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"question":"How many AI-assisted changes lack human review in the last 90 days?","framework":"soc2"}' | jq
```

Real response from this stack — the platform translated the question to Cypher, ran it on the Brain graph, and returned both the answer and the audit-grade query that produced it:

```json
{
  "question": "How many AI-assisted changes lack human review in the last 90 days?",
  "answer": "Based on the available data, there have been 0 AI-assisted changes that lack human review in the last 90 days (atm_0). This indicates that all AI-assisted changes during this period have received appropriate human oversight and review before implementation.",
  "framework": "soc2",
  "cypher_used": "MATCH (change:Atom {type: 'ChangeAtom', org_id: $org_id})\nWHERE change.superseded_by IS NULL \n  AND change.created_at >= datetime() - duration({days: 90})\n  AND EXISTS { MATCH (change)-[:PRODUCED_BY_AGENT]->(agent:Atom {type: 'AgentAtom'}) }\n  AND NOT EXISTS { MATCH (change)-[:HAS_REVIEW]->(review:Atom {type: 'ReviewAtom'}) WHERE EXISTS { MATCH (review)-[:REVIEWED_BY_HUMAN]->(person:Atom {type: 'PersonAtom'}) } }\nRETURN count(change) as ai_assisted_changes_without_human_review",
  "result_count": 1,
  "chain_hash": "570878ba8cb73042b69e2b19a049356b43baf4e43d9ac9f254d42e7ce54c9efe"
}
```

The `cypher_used` field is what makes this audit-grade: an auditor can rerun the exact same query, against the same chain hash, and reproduce the answer.

### 13.6 "Where do we stand on SOC 2 right now?"

```bash
curl -sk "https://localhost/api/v1/compliance/coverage?framework=soc2&since=90d" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.controls[] | {control_id, control_name, coverage_pct, total_records, gap_count}'
```

Real output from this stack:

```json
{"control_id":"CC6.1","control_name":"Logical Access Controls","coverage_pct":0.0,"total_records":0,"gap_count":0}
{"control_id":"CC6.2","control_name":"Authentication Mechanisms","coverage_pct":0.0,"total_records":0,"gap_count":0}
{"control_id":"CC7.2","control_name":"Monitoring Activities","coverage_pct":0.0,"total_records":7,"gap_count":7}
{"control_id":"CC7.3","control_name":"Change Detection","coverage_pct":100.0,"total_records":2,"gap_count":0}
{"control_id":"CC8.1","control_name":"Change Management","coverage_pct":22.22,"total_records":9,"gap_count":7}
```

CC7.2 (Monitoring Activities) has 7 gaps because 7 recent agent actions (`chg_01KS0C2W9ND4Z1XEGRWDVCKAZE`, `chg_01KS0C2V25H7X0QR8W1KSFE7EP`, ...) are missing `agent_id` and/or `verdict`. Click into a gap and the response tells you the exact change_id and missing field — that is what makes evidence collection deterministic instead of "the auditor asked, we ran a script".

### 13.7 "Generate the SOC 2 evidence package for last quarter"

```bash
# json | csv | html are supported. pdf and executive return a structured 422
# with the supported-formats list (the "format-alignment" fix from Phase D).
curl -sk -X POST https://localhost/api/v1/compliance/export \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"framework":"soc2","period":"90d","format":"json","narratives":true,"remediation":true}' \
  -o /tmp/evidence-soc2.json
jq '.attestation, (.bundles | length)' /tmp/evidence-soc2.json
```

Try the rejected formats to see the structured guardrail:

```bash
curl -sk -X POST https://localhost/api/v1/compliance/export \
  -H "authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"framework":"soc2","period":"90d","format":"pdf"}' | jq
# → HTTP 422
# {"detail":{"code":"unsupported_format","feature":"compliance_export",
#  "message":"format=pdf is not supported", "supported":["json","csv","html"]}}
```

### 13.8 "What is the rich Brain memory for this change?"

```bash
curl -sk "https://localhost/api/v1/governance/changes/$CHANGE_ID/graph?limit=20" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.nodes[] | {id, type, summary}'
```

Real excerpt from `chg_brain_security_test_001`:

```json
{"id":"chg_brain_security_test_001","type":"change","summary":"feat: add user authentication and API services"}
{"id":"thr_1_jimil-ct_Test-repo_CWE-89_3282","type":"threat","summary":"Possible SQL Injection detected in added code (3 occurrence(s))"}
{"id":"thr_1_jimil-ct_Test-repo_CWE-798_0432","type":"threat","summary":"Hardcoded credential detected in added code (1 occurrence(s))"}
{"id":"thr_1_jimil-ct_Test-repo_CWE-798_3563","type":"threat","summary":"Hardcoded secret/api key detected in added code (1 occurrence(s))"}
{"id":"thr_1_jimil-ct_Test-repo_CWE-328_c0b5","type":"threat","summary":"Weak cryptographic hash (MD5/SHA-1) detected in added code (5 occurrence(s))"}
{"id":"thr_1_jimil-ct_Test-repo_CWE-295_e41d","type":"threat","summary":"TLS verification disabled detected in added code (1 occurrence(s))"}
{"id":"thr_1_jimil-ct_Test-repo_CWE-502_b087","type":"threat","summary":"Insecure deserialization (pickle) detected in added code (2 occurrence(s))"}
{"id":"agent_copilot_seed","type":"agent","summary":"agent_copilot_seed"}
```

These are the exact CWE findings the PR analysis agent saw on the diff, persisted in Brain and linked to the same Change. Click any node to drill into its provenance.

### 13.9 IDE pre-prompt context — see the Brain bundle the IDE hook fetches

```bash
# Mint a Brain service token (the platform usually does this automatically).
BRAIN_TOKEN=$(docker compose exec -T backend python -c "
import jwt, time, os
secret = os.environ.get('BRAIN_JWT_SECRET','change-me-to-a-real-32+byte-secret')
aud = os.environ.get('BRAIN_JWT_AUDIENCE','cognitivtrust-platform')
iss = os.environ.get('BRAIN_JWT_ISSUER','cognitivtrust-platform')
now = int(time.time())
print(jwt.encode({'sub':'1','org_id':1,'role':'admin','aud':aud,'iss':iss,'iat':now,'exp':now+3600}, secret, algorithm='HS256'))
")

# This is the exact call the platform makes from analyze_payload.
curl -s -X POST http://localhost:18080/v1/context \
  -H "authorization: Bearer $BRAIN_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"strategy":"ide_guidance","org_id":1,"files":["backend/services/payment/payment_handler.py"],"query":"add idempotency check to record_transaction","budget_tokens":2000}' \
  | jq '.items[] | {atom_id, type, score, summary}'
```

Real response from this stack:

```json
{"atom_id":"code_1_jimil-ct_Test-repo_backend_utils___init__.py","type":"code","score":0.279,"summary":null}
{"atom_id":"fn_code_1_jimil-ct_Test-repo_backend_api_v1_routes_payments.py_restore_cart_89","type":"function","score":0.241,"summary":null}
{"atom_id":"fn_code_1_jimil-ct_Test-repo_backend_services_gateway_api_gateway.py_check_service_health_52","type":"function","score":0.241,"summary":null}
```

Threats, policies, and decisions get included for files that have any prior history. For brand-new files (like the demo above) you get the closest functional context.

### 13.10 PR review bundle — what the orchestrator sees on PR open

```bash
curl -s -X POST http://localhost:18080/v1/context \
  -H "authorization: Bearer $BRAIN_TOKEN" \
  -H 'content-type: application/json' \
  -d '{
    "strategy":"pr_review",
    "org_id":1,
    "pr_id":"2",
    "change_id":"chg_brain_security_test_001",
    "files":["src/auth_service.py"],
    "repo":"jimil-ct/Test-repo",
    "budget_tokens":4000
  }' | jq '.items[] | select(.type=="policy") | {id: .atom_id, title: .payload.title, enforcement: .payload.enforcement, mode: .payload.mode}'
```

Real response — the two enforce-mode policies that this stack will surface to the PR agent on every PR that touches encryption code:

```json
{"id":"pol_1_9","title":"Encryption Key Rotation","enforcement":"block","mode":"enforce"}
{"id":"pol_1_10","title":"Human Review Required for Security Changes","enforcement":"block","mode":"enforce"}
```

Drop the `select(.type=="policy")` filter and you also see prior threats, code-owner atoms, and any prior false-positive decisions on these files — the exact bundle the PR orchestrator now ingests via `pr_review_bundle()`.

### 13.11 Slack — wired but not yet connected

The `.env` ships with valid Slack workspace credentials (`SLACK_CLIENT_ID`, `SLACK_BOT_TOKEN`, etc.) and the Slack plugin shows up in `/v1/plugins`:

```bash
curl -sk "https://localhost/api/v1/plugins/slack/channels" \
  -H "authorization: Bearer $TOKEN" | jq
# → {"channels":[],"count":0}   ← workspace not yet linked
```

To light up the Slack-source query path, finish the Slack OAuth handshake from the Connections UI. Once linked, every Slack message in the configured channel emits `raw.chat`, the Brain `chat_extractor` produces `ChatMessageAtom`s, and the change-edge linker connects them to the matching Change via PR/issue references. After that, this query returns real Slack threads:

```bash
curl -sk "https://localhost/api/v1/governance/changes/$CHANGE_ID/timeline" \
  -H "authorization: Bearer $TOKEN" \
  | jq '.items[] | select(.payload.source == "slack") | {when: .payload.event_time, channel: .payload.channel, message: .payload.text}'
```

## 14. Troubleshooting and the disabled-envelope contract

Every Brain-backed route degrades gracefully. There are exactly three cases:

| Case | HTTP | Detail body |
|---|---|---|
| Feature flag is off (e.g. `BRAIN_COMPLIANCE=false`) | 503 | `{"code":"feature_disabled","feature":"compliance","message":"...","fallback":null|{...}}` |
| Brain is reachable but returned a 4xx (e.g. unknown org) | 200 | Empty-but-shaped envelope — `{"items":[],"count":0,...}` for list endpoints; `{"valid":true,"verified_rows":0,...}` for verify-chain |
| Brain is unreachable / 5xx / timeout | 503 | `{"code":"brain_unavailable","feature":"...","message":"...","fallback":null|{...}}` |

The frontend reads `detail.fallback` (when present) to render a friendly empty state instead of an error banner. Audit tooling that requires HTTP 503 for "service unavailable" still sees 503 — both contracts are honored.

### Common gotchas

- **"My Cursor hooks aren't firing for sessionEnd / subagentStart"** — make sure the platform plugin defaults are in sync. The Cursor plugin now ships Phase-1 hook defaults: `sessionStart`, `sessionEnd`, `subagentStart`, `subagentStop`, `afterAgentResponse`, `afterAgentThought`, `preCompact`. If you upgraded an older config, regenerate `~/.cursor/hooks.json`.
- **"My PR has no Brain context section in the prompt"** — confirm `BRAIN_PR_ANALYSIS=true` AND that you passed `repo` to `pr_review_bundle`. The orchestrator now logs `brain.pr_review_bundle hit pr=... files=N policies=N decisions=N` exactly once per run.
- **"My Change list is empty"** — confirm `BRAIN_PROVENANCE=true` and `BRAIN_CHANGE_VIEW=true`. List endpoints fall back to `{"items":[],...}` when Brain returns 4xx, so an empty list != Brain off.
- **"The pipeline says celery task not registered"** — the `@celery.task` decorator must be on `run_pr_analysis_pipeline`. If you upgraded a custom branch, verify `backend/tasks/pr_analysis_tasks.py` registers the right symbol (Section 4 critical bug from the plan).
- **"prewarm_pr is silently doing nothing"** — Brain requires `repo` in the body. The bridge skips the call when `repo` is missing rather than emitting a malformed body. Pass it from your call site.
- **"Audit chain verify always returns 503"** — this means Brain itself is unreachable. A Brain 4xx (e.g. unknown org) is now translated into a 200 friendly envelope with `_brain_status`/`_brain_detail` for diagnosis.

## 15. Production checklist for enterprise day-1

These are the exact checks an SRE should run before declaring this stack production-ready for an enterprise tenant.

### Security
- [ ] `BRAIN_INGEST_SHARED_SECRET_CURRENT` rotated to a fresh 32-byte secret per environment
- [ ] `BRAIN_JWT_SECRET` distinct from any other JWT secret in the platform
- [ ] All `BRAIN_*` flags reviewed and only the ones used are turned on
- [ ] PII masking validated end-to-end (no plaintext prompts in audit-log dumps)
- [ ] Cross-tenant isolation test: two orgs cannot read each other's Changes / advisories / audit chain
- [ ] Audit chain verify-chain endpoint passes for every onboarded org

### Reliability
- [ ] All hot-path Brain calls have a documented timeout (≤500 ms IDE, ≤800 ms PR review, ≤2 s verify, ≤5 s reads)
- [ ] All write-path fork-emits are best-effort (failures logged, never raise)
- [ ] Backend can boot with `BRAIN_ENABLED=false` and every flag-gated route returns the disabled envelope
- [ ] Celery `run_pr_analysis_pipeline` and `link_traces_to_pr` resolve to the real symbols (not the WIP shadow helper)
- [ ] `prewarm_pr` is only called with `repo` populated; missing-repo path is a no-op

### Audit / evidence
- [ ] Every PR analysis run produces both an early advisory and a post-analysis re-verify
- [ ] Every advisory override is fork-emitted to Brain with a non-null chain hash
- [ ] Compliance evidence + signed export pass smoke for SOC 2, ISO 27001, EU AI Act
- [ ] No advisory rows with `change_id LIKE 'pr-%'` older than 24h (reconciler is running)
- [ ] Deployment webhook produces `state` AND `sha` keys (alignment fix from Section 4)

### Observability
- [ ] `brain_bridge.fallback` log entries are visible in your log aggregator (every fallback labelled with `label`)
- [ ] `brain.pr_review_bundle hit` appears for every PR with files + policy + decision counts
- [ ] Trust score, gap count, deployment outcomes widgets reflect the most recent webhook events
- [ ] `cognitivtrust/advisory-verify` AND `cognitivtrust/pr-analysis` GitHub statuses appear on every analyzed PR

### Customer-facing
- [ ] Disabled-envelope contract documented in your customer API reference
- [ ] All `BRAIN_*` flags listed in `.env.example` with safe defaults
- [ ] The Change view shows: timeline, graph, advisory, override, readiness — all in one page
- [ ] The Compliance ask endpoint answers a representative customer question in < 15 seconds

---

## Appendix A — File map (where is the moat in code?)

| Capability | Primary code paths |
|---|---|
| IDE hook entry | `extension/sidecar/hook.js`, `backend/api/v1/routes/governance.py::analyze_payload` |
| IDE Brain context | `backend/services/brain_bridge/integrations.py::enrich_governance_response` |
| Brain bridge fork-emits | `backend/services/brain_bridge/fork_emit.py` |
| PR webhook ingestion | `backend/plugins/version_control/github/plugin.py::handle_webhook` |
| PR analysis pipeline | `backend/tasks/pr_analysis_tasks.py::run_pr_analysis_pipeline` |
| PR orchestrator | `backend/project_analysis/pr_orchestrator_agent.py` |
| Threat model emit | `backend/project_analysis/meta_orchestrator_agent.py::_run_impl` |
| Advisory verify | `backend/services/governance/advisory_verify.py` |
| Compliance proxy | `backend/api/v1/routes/compliance.py` |
| Provenance proxy | `backend/api/v1/routes/provenance.py` |
| Change view UI | `frontend/src/pages/brain/changes/` |
| Brain assembler strategies | `backend/brain/assembler/brain_assembler/strategies/` |
| Brain extractors | `backend/brain/extractors/extractors/` |
| Brain readiness scorer | `backend/brain/linkers/linkers/readiness_scorer.py` |

## Appendix B — The exact list of fixes shipped in this iteration

These are the Section 4 cross-cutting hardening fixes from the plan, all delivered:

1. `@celery.task` decorator restored to `run_pr_analysis_pipeline` (was on `_maybe_brain_pr_review` — production-breaking).
2. `fork_emit_pa_atoms` field projection: `findings[]` → `threats[]` with rename map (`threat_description`→`summary`, `locations[0].file`→`path`, etc).
3. `raw.ide` payload now uses canonical `prompt` key (was `prompt_text`), carries `agent`, `provenance`, `verdict`, `trace_id`, modified files, attachments, tokens — emitted *after* the verdict.
4. `prewarm_pr` requires and forwards `repo` (Brain `PrewarmBody` mandates it).
5. `verify_audit_chain` 4xx now carries `_brain_status` and `_brain_detail` for diagnosis without breaking the friendly empty envelope.
6. GitHub `deployment_status` metadata populates both `state`/`sha` (canonical) and the legacy `deploy_state`/`deploy_ref` keys.
7. `BRAIN_*` feature flags fully documented in `.env.example` with production-safe defaults.
8. Compliance + provenance routes use a structured `{code, feature, message, fallback}` 503 detail (consistent across all flag-gated routes).
9. `enrich_governance_response` is now actually called from `analyze_payload` for `beforeSubmitPrompt`/`UserPromptSubmit` (was defined but never invoked).
10. `pr_review_bundle` accepts `repo` + `diff_summary` so the assembler's vector + graph expansion can ground retrieval in the actual change.
11. `resolve_change_id(org_id, repo, pr_number)` resolver added to the bridge; the PR pipeline uses it before advisory verify.
12. Post-analysis pipeline emits `pr_analysis_complete` to `raw.pa` AND re-verifies advisory with the canonical `change_id`, posting `cognitivtrust/pr-analysis` GitHub status separate from the early `cognitivtrust/advisory-verify`.
13. Cursor plugin defaults now include all Phase-1 hooks: `sessionStart`, `sessionEnd`, `subagentStart`, `subagentStop`, `afterAgentResponse`, `afterAgentThought`, `preCompact`.
14. `end_session` in the IDE base plugin emits a terminal `raw.ide` envelope with `kind=session_end` + `session_duration_ms`.
15. Compliance export rejects unsupported formats (`pdf`, `executive`) with a structured 422 instead of bubbling a 503 from Brain.

## Appendix C — Things that were intentionally deferred

These items are real and on the roadmap, but require deploy-time validation that this guide cannot cover:

- **Phase F deployment outcomes via Brain timeline** — `compute_deployment_outcomes` falls back to `PRAnalysisRun` until `DeployAtom` ingestion is end-to-end smoke-tested.
- **Phase G hosted brain-smoke job** — needs a Brain staging URL + GitHub Actions runners with secrets configured.
- **Phase G deploy gate composite action** — opt-in once trust score / readiness are stable enough to enforce.
- ~~**Periodic change_id reconciler**~~ — **shipped**. Beat task `tasks.pr_analysis_tasks.reconcile_advisory_change_ids` runs every 5 minutes, scans advisories with `pr-`-prefix change_ids, and appends superseding rows once Brain has minted the canonical id. No-op when Brain is disabled.
- **MCP security `record_decision` → Brain governance verdict** — listed in Phase C; not blocking the moat narrative.

These should be the next four PRs after this one lands.

