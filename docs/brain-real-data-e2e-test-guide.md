# Brain Real-Data End-to-End Test Guide

> **Customer or stakeholder demo via Cursor?** Use `docs/brain-mcp-wow-demo.md` — the prescriptive natural-prompt script for a `/Users/jimiljoshi/work` Cursor window. Brain is embedded **inside** the existing MCP tools (`secure_intent`, `verify_dependencies`, `secure_diff_review`); the developer just codes and the platform provides org context automatically. Come back here for the full multi-surface runbook (UI, Slack, GitHub PR checks, API/Postman).

## Verified Customer Demo Runbook

This is the customer-facing demo script. Use this section first. It assumes the presenter does not know Brain internals and only needs to show a working product story with real data already present in the graph.

Verified locally on 2026-05-27:

- Platform: `https://localhost/api/health` returned running.
- Frontend pages: `/`, `/brain/changes`, `/brain/changes/chg_brain_security_test_001`, and `/governance/compliance/gaps` returned `200 text/html`.
- Brain API: `http://localhost:18080/health` returned `{"status":"ok","version":"0.1.0"}`.
- Brain Assembler: `http://localhost:18081/health` returned `{"status":"ok","version":"0.1.0"}`.
- Ask the Brain: `POST /v1/brain/ask` returned a real answer for `chg_brain_security_test_001` with 82 citations and a non-null receipt hash.
- Change graph: `GET /v1/governance/changes/chg_brain_security_test_001/graph` returned 83 nodes and 162 edges.
- Compliance coverage: `GET /v1/compliance/coverage?framework=soc2&since=90d&remediation=true` returned SOC2 coverage from real graph evidence.
- MCP security: intent, plan check, diff review, and dependency verification returned live responses.

Do not demo optional routes that are not verified in this environment. `compliance/access-review` and `compliance/exceptions` returned only a `detail` envelope during verification, so treat them as roadmap/fallback, not a live customer moment. Slack and GitHub PR checks require connected external workspaces/repos; only demo them if those integrations are already connected for the demo org.

### Demo Data To Use

Use these exact values unless the data is intentionally refreshed before the customer session:

- Demo org: `jimil-ct's Workspace`
- Demo user: `jimil@cognitivtrust.com`
- Main UI: `https://localhost`
- API base for Postman: `https://localhost/api`
- Primary change: `chg_brain_security_test_001`
- Primary change title: `feat: add user authentication and API services`
- Owner shown by Brain: `jimil-ct`
- Readiness band shown in list: `blocked`
- Readiness score shown in list: `0.365`
- Risk count shown in list: `12`
- Decision count shown in list: `1`
- Graph size: `83 nodes`, `162 edges`
- Graph threat examples: SQL injection, hardcoded credential, hardcoded secret, weak hash, TLS verification disabled
- Ask receipt hash verified: starts with `sha256:`
- SOC2 coverage verified: `29.41%`
- SOC2 controls verified: `17`
- SOC2 fully compliant controls verified: `5`
- SOC2 gap count verified: `213`
- MCP dependency demo package: `lodash@4.17.20`
- MCP dependency verdict verified: `block`

### Cursor MCP Customer Demo

Use this as the live customer/stakeholder demo. Do not open Postman during this flow unless someone asks for API proof after the demo. The presenter only needs Cursor with the `cognitivtrust` MCP server loaded.

Before starting, open Cursor in `/Users/jimiljoshi/platform`, then reload MCP servers if needed. The expected MCP tools for this demo are:

- `brain.ask`
- `secure_intent`
- `secure_plan_check`
- `secure_diff_review`
- `verify_dependencies`
- `record_security_decision`
- `report_agent_trace`

If a tool is missing, stop the demo and reload MCP servers. Do not improvise with direct API calls in the customer flow.

#### MCP Prompt 1: Explain The Blocked Release

Paste this prompt into Cursor:

```text
Use the Cognitivtrust MCP tool `brain.ask`.

Ask:
"Why is chg_brain_security_test_001 blocked?"

Use this context:
- change_id: chg_brain_security_test_001
- explain: true

After the tool returns, summarize for a customer in 5 bullets:
1. why the change is blocked,
2. the top security risks,
3. how many citations came back,
4. whether the answer is degraded,
5. the chain_hash/receipt value.

Do not call shell or Postman. Use MCP only.
```

Expected result:

- Cursor calls `brain.ask`.
- The response uses `strategy_used=change_view`.
- The response uses `intent=change_why`.
- The answer mentions blockers such as hardcoded credentials, TLS verification disabled, weak hash, insecure deserialization, or SQL injection.
- The response has many citations; the verified run returned `82`.
- The response has a `chain_hash` that starts with `sha256:`.

Presenter says:

> "This is a normal Cursor prompt. Brain answered from real graph evidence, cited the underlying data, and returned a receipt hash. The developer or release owner did not need to know how Brain stores atoms."

#### MCP Prompt 2: Ask For Release Readiness

Paste this prompt:

```text
Use the Cognitivtrust MCP tool `brain.ask`.

Ask:
"Can we ship chg_brain_security_test_001 now? Explain the release readiness, security blockers, missing operational signals, and what the owner should do next."

Use this context:
- change_id: chg_brain_security_test_001
- explain: true

Return the answer as:
- Customer-ready summary
- Blockers
- Missing data Brain is honest about
- Next actions
- Receipt/citation summary

Use MCP only.
```

Expected result:

- Cursor calls `brain.ask`.
- The answer should explain that the change is not ready / blocked.
- It should preserve the verified risk story for `chg_brain_security_test_001`.
- If operating signals such as on-call, canary, performance, SLO, or customer commitments are missing, call that out as missing data instead of treating it as passed.

Presenter says:

> "This is the coworker moment: Brain does not just say yes or no. It explains what is known, what is risky, what data is missing, and what to do next."

#### MCP Prompt 3: Show Security Planning Before Code

Paste this prompt:

```text
Use Cognitivtrust MCP tools only.

First call `secure_intent` with:
- task: Add OAuth callback validation for tenant login.
- files_touched: ["auth.py"]
- repo_signals: {"repo":"cognitivtrust/platform","area":"auth","change_id":"chg_brain_security_test_001"}

Then call `secure_plan_check` with the returned context_id and this plan:
"Implement OAuth callback validation. Validate state and nonce, bind callback to tenant, use allowlisted redirect URI, reject missing PKCE verifier, add audit log and tests."

After both tools return, explain to a customer:
1. what Brain context was attached,
2. which controls are missing,
3. why the plan is incomplete,
4. how this prevents mistakes before code is written.

Use MCP only. Do not edit files.
```

Expected result:

- Cursor calls `secure_intent`.
- `secure_intent` returns a `context_id`.
- The response includes `brain_context`.
- Cursor calls `secure_plan_check` with that same `context_id`.
- The verified run returned `status=incomplete`.
- Missing controls included examples such as `inter_service_authn`, `identity_propagation`, `state_precondition`, `idempotency_key`, `pii_field_encryption`, `secret_externalization`, and `ssrf_egress_allowlist`.

Presenter says:

> "Before implementation, the developer gets organization-specific security expectations in the IDE. This is where Brain reduces rework and missed controls."

This prompt can take around two minutes because `secure_plan_check` invokes the policy critic model. For a smooth customer demo, run this once before the meeting and keep the result visible in Cursor.

#### MCP Prompt 4: Review A Risky Diff

Paste this prompt:

```text
Use Cognitivtrust MCP tools only.

Use the context_id from the previous `secure_intent` result if available. If not available, first call `secure_intent` for:
"Review OAuth callback code that handles redirect_uri and token exchange."

Then call `secure_diff_review` with this diff:

diff --git a/backend/api/v1/routes/auth.py b/backend/api/v1/routes/auth.py
+def callback(request):
+    redirect_uri = request.query_params.get("redirect_uri")
+    token = requests.get(redirect_uri, verify=False).text
+    return {"token": token}

After the tool returns, explain:
- the verdict,
- any findings,
- what Brain/security context was used,
- what a developer should change before merging.

Use MCP only. Do not edit files.
```

Expected result:

- Cursor calls `secure_diff_review`.
- The response includes a verdict and `brain_context`.
- If findings are empty in the current model run, explain that the tool still attached Brain context and completed the review; then continue to the dependency demo, which has a deterministic block in this environment.

Presenter says:

> "The same context ID follows the work from intent to plan to diff. That gives the developer continuity instead of disconnected security checks."

#### MCP Prompt 5: Block A Risky Dependency

Paste this prompt:

```text
Use the Cognitivtrust MCP tool `verify_dependencies`.

Check this dependency request:
- source: mcp
- install_command: npm install lodash@4.17.20
- package_manager: npm
- package: ecosystem=npm, name=lodash, requested_specifier=4.17.20, resolved_version=4.17.20, dependency_group=runtime, source_file=package.json
- project_context: repo_full_name=cognitivtrust/platform, branch=demo

After the tool returns, explain the verdict for a customer:
1. whether it is allowed or blocked,
2. how many packages were blocked/risky,
3. why this matters before install or merge.

Use MCP only. Do not run npm install.
```

Expected result:

- Cursor calls `verify_dependencies`.
- The verified run returned `verdict=block`.
- `blocked_packages` length was `1`.

Presenter says:

> "This is enforceable guardrail behavior. The IDE can stop a risky package before the dependency enters the repo."

#### MCP Prompt 6: Compliance Question Through Brain

Paste this prompt:

```text
Use the Cognitivtrust MCP tool `brain.ask`.

Ask:
"Are we SOC2 ready based on the real evidence in Brain? Summarize coverage, major gaps, and what evidence is missing."

Use this context:
- repo: cognitivtrust/platform
- explain: true

Return:
- SOC2 readiness summary
- top gaps
- evidence/citation summary
- chain_hash/receipt if present

Use MCP only.
```

Expected result:

- Cursor calls `brain.ask`.
- The response routes to compliance/compliance evidence when available.
- If the answer is degraded or sparse, say that the API validation has verified SOC2 coverage separately and that this MCP prompt is the natural-language IDE surface.

Presenter says:

> "The same Brain can answer compliance questions in the IDE, while the dashboard/API can still provide the raw control-level evidence."

#### MCP Prompt 7: Close The Demo

Paste this prompt:

```text
Using only the MCP results above, create a 60-second customer closing summary.

Mention:
- Brain answered a release question from real graph data.
- The answer had citations and a receipt hash.
- Security planning used organization context before code.
- Dependency verification blocked lodash@4.17.20.
- Missing plugin data was called out honestly instead of hallucinated.

Do not add claims that were not shown by the MCP tool outputs.
```

Expected result:

- Cursor produces a concise close using only tool outputs.
- The presenter can read it verbatim.

### Postman/API Validation Artifacts

Use Postman after the MCP demo to test the APIs we built across multiple scenarios. Do not use Postman as the primary customer demo path.

- Collection: `docs/postman/Brain-Context-Contract-Platform.postman_collection.json`
- Environment: `docs/postman/Brain-Context-Contract-Platform.postman_environment.json`
- Real-data body/scenario guide: `docs/brain-real-data-api-scenarios.md`

### API Verification Setup

Before the customer call, confirm the running stack:

```bash
docker compose ps
curl -ksS https://localhost/api/health
curl -sS http://localhost:18080/health
curl -sS http://localhost:18081/health
```

Expected result:

- `backend`, `frontend`, `mcp-gateway`, `brain-api`, `brain-assembler`, `neo4j-brain`, `redpanda`, and `postgres-brain` are running or healthy.
- Platform health says `running`.
- Brain health says `ok`.

For this verified demo, the backend must have Ask enabled:

```bash
docker exec backend sh -lc 'env | sort | grep BRAIN_ASK'
```

Expected result:

```text
BRAIN_ASK_ENABLED=true
BRAIN_ASK_DEFAULT_STRATEGY=auto
```

If `BRAIN_ASK_ENABLED` is missing, enable it before the customer demo and restart the backend.

### Presenter Login

Open `https://localhost`.

Sign in as the demo user. After login, the presenter should say:

> "We are starting from the normal Platform UI. The audience does not need to know anything about Brain. We will ask normal release, security, and compliance questions, and Brain will answer from data already collected in the organization."

### Act 1: Show The Live Change List

Primary path: UI.

1. Open `https://localhost/brain/changes`.
2. Find `feat: add user authentication and API services`.
3. Confirm it shows `blocked`, score around `0.365`, owner `jimil-ct`, and risk count `12`.
4. Click the row.

Expected customer-visible result:

- The page opens the change view for `chg_brain_security_test_001`.
- The audience sees this is not a synthetic prompt. It is a real change already in the graph.

Presenter says:

> "Brain is not just searching text. It has already correlated this change with ownership, risks, decisions, code, dependencies, and verification evidence."

Postman fallback:

```http
GET {{BASE_URL}}/v1/governance/changes/recent?limit=6
Authorization: Bearer {{TOKEN}}
```

Expected fields:

- `change_id`: `chg_brain_security_test_001`
- `title`: `feat: add user authentication and API services`
- `readiness_band`: `blocked`
- `readiness_score`: `0.365`
- `risk_count`: `12`
- `decision_count`: `1`

### Act 2: Ask Why The Release Is Blocked

Primary path: Postman today. Use UI Ask if the Ask page is available in the build being demonstrated.

In Postman:

```http
POST {{BASE_URL}}/v1/brain/ask
Authorization: Bearer {{TOKEN}}
Content-Type: application/json
```

Body:

```json
{
  "question": "Why is chg_brain_security_test_001 blocked?",
  "context": {
    "change_id": "chg_brain_security_test_001"
  },
  "explain": true
}
```

Expected verified result:

- `strategy_used`: `change_view`
- `intent`: `change_why`
- `degraded`: `false`
- `citations`: `82` items
- `chain_hash`: starts with `sha256:`
- Answer includes real blockers such as hardcoded credentials, TLS verification disabled, weak cryptographic hash, insecure deserialization, and SQL injection signals.

Presenter says:

> "This answer is backed by citations from the graph. It is not a generic model response. The receipt hash ties the visible answer to the cited evidence returned after access control and PII filtering."

Do not scroll through all 82 citations. Show the first 3-5, then show `chain_hash`.

### Act 3: Show The Graph Behind The Answer

Primary path: UI.

1. Open `https://localhost/brain/changes/chg_brain_security_test_001`.
2. Show the graph/timeline section if present in the page.
3. Highlight the linked risk/security nodes.

Postman fallback:

```http
GET {{BASE_URL}}/v1/governance/changes/chg_brain_security_test_001/graph?limit=200
Authorization: Bearer {{TOKEN}}
```

Expected verified result:

- `enabled`: `true`
- `nodes`: `83`
- `edges`: `162`
- Node types include `change`, `threat`, `verification`, `dependency`, `decision`, `function`, `code`, `import`, `agent`, and `repo`.
- Threat examples include SQL injection, hardcoded credential, hardcoded secret, weak cryptographic hash, and TLS verification disabled.

Presenter says:

> "This is why the answer is useful to a release owner. Brain connects the change to threats, code, dependencies, verification, and decisions, then brings that context back into the workflow."

### Act 4: Show Release Readiness

Primary path: UI change view.

1. Stay on `https://localhost/brain/changes/chg_brain_security_test_001`.
2. Show readiness state if rendered in the page.
3. Explain that this change is currently blocked.

Postman fallback:

```http
GET {{BASE_URL}}/v1/governance/changes/chg_brain_security_test_001/readiness-gate
Authorization: Bearer {{TOKEN}}
```

Expected verified result:

- `enabled`: `true`
- `score`: `0.365`
- Gates are returned for `TimeWindow`, `OnCall`, `Capacity`, `SloBudget`, `CustomerCommitment`, `Canary`, and `Performance`.
- In this verified graph, the gates return `unknown` where optional operating data is not present.

Presenter says:

> "The product is honest about missing operational signals. It does not invent on-call, SLO, canary, or customer commitment data when those plugins have not supplied it yet."

### Act 5: Show Compliance Evidence

Primary path: UI.

1. Open `https://localhost/governance/compliance/gaps`.
2. Show compliance gaps if the page renders them.
3. Explain that this view is based on graph evidence and control mapping.

Postman fallback:

```http
GET {{BASE_URL}}/v1/compliance/coverage?framework=soc2&since=90d&remediation=true
Authorization: Bearer {{TOKEN}}
```

Expected verified result:

- `framework`: `soc2`
- `overall_coverage_pct`: `29.41`
- `total_controls`: `17`
- `fully_compliant_controls`: `5`
- `gap_count`: `213`
- `chain_hash`: non-empty
- Sample controls include `CC6.1`, `CC6.2`, `CC6.3`, `CC7.2`, `CC7.3`, `CC8.1`, `CC3.1`, `CC9.1`, and `PI1.1`.

Presenter says:

> "An auditor can see which controls have evidence, where gaps exist, and get a receipt for the evidence view. This is the same graph, not a separate spreadsheet."

Do not demo `access-review` or `exceptions` in this environment unless they are fixed and re-verified. During verification, those endpoints did not return populated demo data.

### Act 6: Show Developer MCP Context

Primary path: Cursor/MCP if the presenter is comfortable using Cursor. Postman is acceptable for stakeholders because it shows the same backend tool contract.

Step 1, classify intent:

```http
POST {{BASE_URL}}/v1/mcp_security/intent
Authorization: Bearer {{TOKEN}}
Content-Type: application/json
```

Body:

```json
{
  "task": "Add OAuth callback validation for tenant login",
  "files_touched": ["backend/api/v1/routes/auth.py"],
  "repo_signals": {
    "repo": "cognitivtrust/platform"
  }
}
```

Expected verified result:

- Response includes a `context_id`.
- `brain_context.available` is `true`.
- `brain_context.typed_bundle` exists.
- Brain context keys include security, compliance, ownership, history, operating, business, and work slices.

Presenter says:

> "Before a developer writes code, the security tool pulls org context from Brain and creates a context ID that the next tools reuse."

Step 2, check a plan:

```http
POST {{BASE_URL}}/v1/mcp_security/plan_check
Authorization: Bearer {{TOKEN}}
Content-Type: application/json
```

Body:

```json
{
  "context_id": "{{CONTEXT_ID_FROM_INTENT}}",
  "plan": "Implement OAuth callback validation. Validate state and nonce, bind callback to tenant, use allowlisted redirect URI, reject missing PKCE verifier, add audit log and tests."
}
```

Expected verified result:

- `status`: `incomplete`
- `missing_controls` includes `inter_service_authn`, `identity_propagation`, `state_precondition`, `idempotency_key`, `pii_field_encryption`, `secret_externalization`, and `ssrf_egress_allowlist`.
- `brain_context.typed_bundle` exists in the response.

Presenter says:

> "The plan sounds reasonable, but Brain-backed policy context still identifies missing enterprise controls before code is merged."

This call can take around two minutes because it invokes the policy critic model. Start it before the customer meeting if you want a faster demo.

Step 3, check a dependency:

```http
POST {{BASE_URL}}/v1/mcp_security/verify_dependencies
Authorization: Bearer {{TOKEN}}
Content-Type: application/json
```

Body:

```json
{
  "source": "mcp",
  "install_command": "npm install lodash@4.17.20",
  "package_manager": "npm",
  "packages": [
    {
      "ecosystem": "npm",
      "name": "lodash",
      "requested_specifier": "4.17.20",
      "resolved_version": "4.17.20",
      "dependency_group": "runtime",
      "source_file": "package.json"
    }
  ],
  "project_context": {
    "repo_full_name": "cognitivtrust/platform",
    "branch": "demo"
  }
}
```

Expected verified result:

- `verdict`: `block`
- `blocked_packages`: length `1`

Presenter says:

> "The same developer workflow can block risky dependency choices before they become production exposure."

### Act 7: Show Provenance And Receipt

Primary path: Postman.

```http
GET {{BASE_URL}}/v1/provenance/changes/chg_brain_security_test_001?explain=true
Authorization: Bearer {{TOKEN}}
```

Expected verified result:

- `change_id`: `chg_brain_security_test_001`
- `change.title`: `feat: add user authentication and API services`
- `change.readiness_band`: `blocked`
- `chain_hash`: non-empty
- `outcome_strip.status`: `empty` in this graph because deploy/release/outcome data is not populated for this change.

Presenter says:

> "For audit, we can show where the answer came from and get a hash for the evidence view. If deployment outcome plugins are not connected yet, the product states that honestly."

### Act 8: Close With The Customer Story

End the demo with this exact summary:

> "A release owner can see a blocked change, ask why it is blocked, inspect the evidence graph, check readiness, show SOC2 coverage, and use the same context in developer security tools. Brain is using real organization data already in the graph, cites the sources it used, respects access boundaries, and clearly marks missing optional plugin data instead of hallucinating."

### What Not To Demo Yet In This Environment

Do not show these as live customer moments unless they are re-verified immediately before the demo:

- Slack `/ask-brain`: requires a connected Slack app/workspace and channel allowlist.
- GitHub PR check/comment: requires a connected GitHub repo with a live PR/check run.
- Repo RBAC contrast with a restricted user: this local workspace currently has one real org member, so create and verify a restricted demo user before showing the contrast.
- Compliance access-review and exception register: endpoints were present but did not return populated demo data during verification.
- Operating gates such as on-call, SLO budget, canary, performance, customer commitment: readiness returns these gates, but the current graph has no signals recorded for them.

### Exact Demo Verification Commands

Use these if a stakeholder asks, "How do we know this is real?"

Mint a local demo token:

```bash
TOKEN=$(python3 - <<'PY'
import os, re, time, jwt
secret = re.search(r'^JWT_SECRET=(.*)$', open('.env').read(), re.M).group(1).strip().strip('"').strip("'")
print(jwt.encode(
    {'sub': '1', 'org_id': 1, 'org_role': 'owner', 'roles': ['admin'], 'iat': int(time.time()), 'exp': int(time.time()) + 86400},
    secret,
    algorithm='HS256',
))
PY
)
BASE=https://localhost/api
```

Verify Ask:

```bash
curl -ksS "$BASE/v1/brain/ask" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"question":"Why is chg_brain_security_test_001 blocked?","context":{"change_id":"chg_brain_security_test_001"},"explain":true}' \
  | jq '{strategy_used,intent,chain_hash,citations_count:(.citations|length),degraded}'
```

Verify graph:

```bash
curl -ksS "$BASE/v1/governance/changes/chg_brain_security_test_001/graph?limit=200" \
  -H "Authorization: Bearer $TOKEN" \
  | jq '{enabled, change_id, nodes:(.nodes|length), edges:(.edges|length), types:([.nodes[]?.type] | group_by(.) | map({type:.[0], count:length}))}'
```

Verify SOC2:

```bash
curl -ksS "$BASE/v1/compliance/coverage?framework=soc2&since=90d&remediation=true" \
  -H "Authorization: Bearer $TOKEN" \
  | jq '{framework, overall_coverage_pct, total_controls, fully_compliant_controls, gap_count, chain_hash}'
```

Verify MCP dependency block:

```bash
curl -ksS "$BASE/v1/mcp_security/verify_dependencies" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"source":"mcp","install_command":"npm install lodash@4.17.20","package_manager":"npm","packages":[{"ecosystem":"npm","name":"lodash","requested_specifier":"4.17.20","resolved_version":"4.17.20","dependency_group":"runtime","source_file":"package.json"}],"project_context":{"repo_full_name":"cognitivtrust/platform","branch":"demo"}}' \
  | jq '{verdict, blocked:(.blocked_packages|length), risky:(.risky_packages|length)}'
```

Everything below this point is the broader validation guide. Use it after the customer demo, not during the main stakeholder walkthrough.

This guide helps a tester validate the Brain Context Contract and the 7-feature wiring with real data already ingested into Brain. It is written for an end user who does not know Brain internals: start from visible product surfaces, ask realistic questions, capture evidence, and only use API/CLI checks when the UI result needs explanation.

This is not a mock, unit, or fixture test plan. A passing run means the live stack can answer useful, sourced questions from the data your organization has actually connected.

## Test Mindset

- Test like a real manager, developer, security engineer, release owner, auditor, or Slack user.
- Prefer UI, Slack, GitHub, and IDE/MCP flows first. Use API calls to confirm data availability or capture machine-verifiable evidence.
- An empty result is acceptable only when it clearly says the relevant data slice is missing, optional plugins are not installed, or RBAC filtered the answer.
- Every sourced answer should provide citations, a `chain_hash`, or another audit receipt appropriate to the surface.
- Never seed synthetic data during this guide unless you are explicitly testing a non-production sandbox and record it as seeded data.

## Customer Demo Mode

Use this section when the goal is to demo Brain to customers, executives, or internal stakeholders. The rest of the guide has the full validation detail; this section tells you how to present it as an end-user journey.

### Demo Principle

The audience should see **normal work surfaces first**:

1. Platform UI when the feature has a visible product page.
2. Slack when the feature is a chat workflow.
3. Cursor/MCP when the feature is a developer workflow.
4. GitHub when the feature is a PR workflow.
5. Postman only when the UI is not available yet, hidden behind a feature flag, or you need to show the exact API receipt (`chain_hash`, citations, repo scopes).

Do not explain atom names unless someone asks. Phrase the demo as: "Brain knows the organization's code, work history, risk, ownership, and audit evidence, and brings it into the tool the user is already using."

### Demo Roles

Pick one real user account per role before the demo:

- **Developer:** has access to the demo repo and can use Cursor/MCP.
- **Engineering manager:** can open Ask the Brain, release readiness, and change pages.
- **Security/compliance user:** can open compliance, provenance, policy, and evidence views.
- **Restricted developer:** has access to only one or two repos, used to prove RBAC filtering.
- **Admin:** can see all repos and access-review data, used only for the RBAC contrast.

### Demo Data Sheet

Fill this before going in front of stakeholders:

```text
Demo org:
Demo user:
Restricted user:
Admin user:
Primary repo:
Denied repo:
Primary service:
Change ID:
PR number:
PR URL:
Slack channel:
Cursor workspace:
Known file with history:
Known policy:
Known threat/CVE:
Known compliance framework:
Optional populated slices: tickets / docs / runtime / customer / access / deploy / cost / presence
Optional empty slices to call out honestly:
```

### UI vs Postman Decision Rule

For every scenario below, choose the path this way:

- **Use UI** if the page/widget exists and can show the outcome clearly to a non-technical stakeholder.
- **Use Slack/GitHub/Cursor** if the feature is naturally consumed there.
- **Use Postman** if the UI is missing, incomplete, still behind a flag, or you need to prove the response contract.
- **Use both UI and Postman** for audit-heavy demos: show the friendly UI first, then show the `chain_hash` and citations in Postman.

### Recommended Customer Demo Order

This order tells a coherent story without requiring the audience to know Brain internals:

1. **Repo-scoped login:** restricted developer sees only allowed repos.
2. **Ask the Brain:** manager asks, "Why is this release delayed?"
3. **Release readiness:** manager opens the change and sees blockers/gates.
4. **Cursor/MCP:** developer asks for intent context, checks a plan, reviews a diff.
5. **GitHub PR:** stakeholder sees the Brain Trust Score check/comment.
6. **Slack:** on-call asks `/ask-brain status <service>` or `/ask-brain why slow <service>`.
7. **Compliance:** auditor opens coverage/evidence and verifies the audit chain.
8. **Provenance:** auditor opens the change lineage and verifies AI/human oversight.
9. **Postman proof:** show the same answer through `/v1/brain/ask` with citations and `chain_hash`.

### Demo Evidence Pack

Capture these for the final stakeholder recap:

- Screenshot of the Platform answer/change/readiness/compliance/provenance page.
- Slack permalink for `/ask-brain` answer.
- GitHub PR URL showing `cognitivtrust/pr-analysis`.
- Cursor screenshot showing MCP result with Brain context.
- Postman response JSON showing `answer`, `citations`, `repo_scopes_applied` if present, and `chain_hash`.
- Note for every empty optional section: `missing plugin data`, `RBAC filtered`, or `feature flag disabled`.

### Customer-Friendly Pass Statement

At the end of the demo, you should be able to say:

> "A user can ask a business, security, release, or compliance question from the UI, Slack, Cursor, GitHub, or Postman. Brain answers from real organization data, cites the source, enforces repo access, and gives an audit receipt. When a data source is not connected yet, the product says that clearly instead of pretending."

## Preconditions Checklist

Before starting, confirm:

- Platform backend, frontend, Brain API, Brain database, graph/vector services, Redis/queue workers, and MCP gateway are running and reachable.
- A tester can sign in to Platform and has at least one organization.
- The tester has access to at least one repository with real Brain data.
- `BRAIN_ENABLED=true`.
- `BRAIN_INGEST_ENABLED=true`.
- `BRAIN_ASK_ENABLED=true`.
- `BRAIN_PR_ANALYSIS=true` for GitHub PR comment/check scenarios.
- `BRAIN_IDE_GUIDANCE=true` for IDE/MCP Brain context scenarios.
- `BRAIN_GOVERNANCE=true` for governance traces from MCP tools.
- `BRAIN_CHANGE_VIEW=true` for change list, timelines, graphs, and readiness.
- `BRAIN_VERIFY_AGENT=true` if agent verification flows are part of the run.
- `BRAIN_COMPLIANCE=true` for compliance dashboard, evidence, coverage, export, commitments, access review, exceptions, and data flows.
- `BRAIN_PROVENANCE=true` for provenance pages and lineage endpoints.
- `BRAIN_NL_QUERY=true` for compliance natural-language asks.
- `BRAIN_SLACK=true` and `BRAIN_SLACK_REACTIONS=true` for Slack ingestion and feedback.
- `BRAIN_REPO_RBAC_ENFORCE=true` for repo-scope filtering tests.
- `MCP_SECURITY_V1_ENABLED=true` for `secure_intent` and `secure_plan_check`.
- `MCP_SECURITY_SECURE_DIFF_REVIEW_ENABLED=true` for `secure_diff_review`.
- `MCP_SECURITY_SCA_ENABLED=true` for `verify_dependencies`.
- Real GitHub, IDE, Slack, project-analysis, governance, and external-intel data exists in Brain.
- Optional plugin data is present if those scenarios are expected to be non-empty: Jira/Linear, Confluence/Notion/docs, Sentry/Datadog/PagerDuty/Grafana, Snyk/Semgrep/Trivy/CodeQL/GitGuardian, Salesforce/HubSpot/Zendesk, cloud audit, Okta/Azure AD/AWS IAM.
- Slack app is installed, signed requests are configured, and slash command `/ask-brain` points to the Platform Slack webhook route if Slack scenarios are tested.
- GitHub app/webhook/check permissions are configured if PR scenarios are tested.
- The tester knows the values for `$BASE_URL`, `$TOKEN`, `$ORG_ID`, at least one `$REPO`, and one `$PR_NUMBER` or `$CHANGE_ID`.

## Quick Discovery: What Data Do I Have?

Use this section before running the scenario matrix. The goal is to find one repo and one change that are rich enough to test end to end.

For a customer/stakeholder demo, do the discovery **before** the meeting. During the meeting, avoid exploratory clicking. Use the demo data sheet above and open only known-good examples.

### 1. Find Repos In Scope

In Platform UI:

1. Sign in as the tester.
2. Open the organization workspace.
3. Go to the projects, repositories, or governance change view.
4. Note 2 repositories:
  - one repo the tester should be allowed to see;
  - one repo the tester should not be allowed to see, if testing RBAC.

Helpful API check:

```bash
curl -sS "$BASE_URL/v1/governance/changes/recent?limit=20" \
  -H "Authorization: Bearer $TOKEN" | jq '.items[] | {change_id, repo_name, pr_number, title, status}'
```

If every repo is missing, check whether `BRAIN_PROVENANCE` / `BRAIN_CHANGE_VIEW` is disabled, the GitHub extractor has not ingested changes, or the user's token has no repo scopes.

### 2. List Recent Changes

In Platform UI:

1. Open the governance change list or release readiness page.
2. Sort by most recent.
3. Choose a change with a title, repo, PR number, readiness score or status, and at least a few timeline events.

Helpful API check:

```bash
curl -sS "$BASE_URL/v1/governance/changes?limit=50" \
  -H "Authorization: Bearer $TOKEN" | jq '.items[] | {change_id, repo_name, pr_number, readiness_band, risk_count, decision_count}'
```

### 3. Identify A Good `change_id` / PR Number

Pick a candidate where at least 3 of these are true:

- It has a GitHub PR number.
- It has governance decisions or MCP traces.
- It has threats, policies, external intel, or dependency findings.
- It has provenance lineage.
- It has CI/check run or PR-analysis data.
- It has Slack or discussion references.
- It has deploy/release/runtime data, if those plugins are installed.
- It has docs/ADR/RFC/decision history.

Helpful API checks:

```bash
curl -sS "$BASE_URL/v1/governance/changes/$CHANGE_ID/timeline" \
  -H "Authorization: Bearer $TOKEN" | jq '{enabled, change_id, events_count: (.events // [] | length), extras}'

curl -sS "$BASE_URL/v1/governance/changes/$CHANGE_ID/graph?limit=120" \
  -H "Authorization: Bearer $TOKEN" | jq '{nodes: (.nodes // [] | length), edges: (.edges // [] | length)}'
```

### 4. Confirm Key Atom Families Exist

For a non-expert, the simplest signal is citations and timeline labels:

- Threats and policies: look for risk, CWE, policy, finding, exception, or security sections in PR comments, readiness, Ask answers, and compliance gaps.
- Provenance: open the provenance page for the change and verify lineage nodes, human verdicts, policy ids, and chain hash.
- External intel: ask about KEV/CVE risk by repo and look for CVE, EPSS, KEV, ransomware, vulnerable package, or scanner citations.
- Governance traces: run an MCP tool and then check the change timeline, provenance, or compliance evidence for `mcp.*` / governance trace events.

Optional direct MCP check if Brain direct tools are enabled:

```json
{
  "tool": "brain.atoms.list",
  "arguments": {
    "org_id": "$ORG_ID",
    "type": "threat",
    "change_id": "$CHANGE_ID",
    "limit": 20
  }
}
```

### 5. Detect Empty Optional Plugin Slices

Use the product result first:

- Runtime empty: Slack `why slow`, incident response asks, and readiness operating panels should say no runtime/incident/SLO data is available.
- Customer empty: customer impact, commitments, and "who is affected" answers should say customer plugins are not populated.
- Docs empty: design history asks should say no ADR/RFC/document atoms were found.
- Access empty: access review should show zero grants/JIT rows, not a generic error.
- Ticket empty: release/readiness/business context should say no Jira/Linear ticket atoms found.

Use API checks when needed:

```bash
curl -sS "$BASE_URL/v1/compliance/commitments" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"period":"90d"}' | jq '{count, chain_hash}'

curl -sS "$BASE_URL/v1/compliance/access-review" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"period":"90d","unused_threshold_days":60}' | jq '{count, chain_hash}'

curl -sS "$BASE_URL/v1/compliance/data-flows" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"classification":"pii"}' | jq '{count, chain_hash}'
```

If the endpoint returns HTTP 503 with `feature_disabled`, treat it as a flag/setup issue. If it returns HTTP 200/structured response with `count: 0`, treat it as missing real data unless the UI contradicts it.

## Scenario Matrix

Use this as the coverage map. Detailed steps for each scenario follow.

When presenting, use the **Primary demo surface** first. If that surface is not available in the current environment, use the **Postman fallback** endpoint in the appendix.

### Demo Surface Map

Use this map during the customer demo to decide what to open.


| Scenario group             | Primary demo surface               | Postman/API fallback                                                   | What to prove                                                   |
| -------------------------- | ---------------------------------- | ---------------------------------------------------------------------- | --------------------------------------------------------------- |
| Ask the Brain              | Platform Ask UI, if available      | `POST /v1/brain/ask`                                                   | sourced answer, citations, `chain_hash`, repo-scoped citations  |
| Release readiness          | Change/readiness page              | `GET /v1/governance/changes/{id}/readiness-gate`                       | readiness band, component breakdown, gate reasons               |
| Compliance                 | Compliance dashboard/widgets       | `/v1/compliance/evidence`, `/coverage`, `/gaps-detail`, `/export`      | control coverage, evidence package, audit proof                 |
| Extended compliance slices | New compliance widgets if enabled  | `/commitments`, `/access-review`, `/exceptions`, `/data-flows`         | real rows or clear optional-data empty state                    |
| Provenance                 | Provenance page                    | `GET /v1/provenance/changes/{id}` + `POST /v1/compliance/verify-chain` | lineage, human oversight, AI actions, chain verification        |
| Developer MCP              | Cursor in `/Users/jimiljoshi/work` | `/v1/mcp_security/`* HTTP equivalents                                  | Brain context appears before plan/diff/dependency decisions     |
| PR workflow                | GitHub PR page                     | PR analysis/check endpoints or webhook logs                            | `cognitivtrust/pr-analysis`, Trust Score, actionable comment    |
| Slack workflow             | Slack slash command                | Slack webhook form-urlencoded request or `POST /v1/brain/ask`          | command parses, response is useful, permalink/evidence captured |
| Repo RBAC                  | UI with restricted user vs admin   | Ask/changes requests with restricted token                             | denied repo hidden, citations filtered                          |


### Postman Environment Variables

Create a Postman environment named `Brain Real Data Demo` with these variables:

```text
BASE_URL = http://localhost:8000
TOKEN = <platform-jwt-for-demo-user>
ADMIN_TOKEN = <platform-jwt-for-admin-user>
RESTRICTED_TOKEN = <platform-jwt-for-restricted-user>
ORG_ID = 1
REPO = owner/repo
DENIED_REPO = owner/private-repo
CHANGE_ID = <real-change-id>
PR_NUMBER = 123
SERVICE = auth-service
CONTEXT_ID = <from secure_intent>
```

In Postman, every request should include:

```text
Authorization: Bearer {{TOKEN}}
Content-Type: application/json
```

For RBAC scenarios, duplicate the request and switch `TOKEN` to `RESTRICTED_TOKEN` or `ADMIN_TOKEN`.


| Scenario                           | Surface            | Route/tool                                                   | Expected evidence                                       | Required data                                                      |
| ---------------------------------- | ------------------ | ------------------------------------------------------------ | ------------------------------------------------------- | ------------------------------------------------------------------ |
| Manager asks why release delayed   | Platform Ask / API | `POST /v1/brain/ask`                                         | sourced answer, blockers, citations, `chain_hash`       | change, readiness, threat/review/decision, optional ticket/runtime |
| Developer asks who owns a file     | Ask / IDE / MCP    | `brain.ask` or `POST /v1/brain/ask`                          | owner/expert list, cited decisions/reviews              | person/team/repo/expertise or decision history                     |
| Security asks KEV/CVE risk by repo | Ask / MCP          | `brain.ask`, `verify_dependencies`                           | CVE/KEV/EPSS citations, affected repo/package           | external intel, dependency/threat/scan atoms                       |
| Slack status                       | Slack              | `/ask-brain status <service>`                                | in-channel answer, citations or missing-data message    | Slack app, service/change data                                     |
| Slack why slow                     | Slack              | `/ask-brain why slow <service>`                              | incident/runtime/SLO answer or optional-plugin fallback | runtime/Sentry/Datadog/PagerDuty data                              |
| Slack reactions feedback           | Slack              | message reactions                                            | feedback captured and reflected later                   | Slack events, reactions scope, `BRAIN_SLACK_REACTIONS`             |
| IDE secure intent                  | MCP / IDE          | `secure_intent`                                              | security brief, `context_id`, Brain context             | policies/rules/IDE guidance                                        |
| IDE secure plan check              | MCP / IDE          | `secure_plan_check`                                          | complete/warn/insecure status, missing controls         | prior `context_id`, policies/controls                              |
| IDE secure diff review             | MCP / IDE          | `secure_diff_review`                                         | ok/warn/block findings, governance trace                | diff, policies, threats, optional ADR/data classification          |
| Dependency verification            | MCP / IDE          | `verify_dependencies`                                        | verdict plus `brain_context`                            | SCA sources, external intel, license/SBOM optional                 |
| Agent trace report                 | MCP / IDE          | `report_agent_trace`                                         | inserted attribution rows, governance trace             | committed files, repo access                                       |
| PR comment/check                   | GitHub             | `cognitivtrust/pr-analysis`                                  | green/yellow/red check, Brain Trust Score comment       | GitHub app, PR analysis, change atoms                              |
| Release readiness                  | Platform UI/API    | readiness page, `/v1/governance/changes/{id}/readiness-gate` | score, band, gates, blockers                            | change, threats, reviews, decisions, optional ops/customer         |
| Compliance dashboard               | Platform UI/API    | `/v1/compliance/*`                                           | coverage, evidence, gaps, exports, chain hash           | compliance evidence, policy, provenance                            |
| Compliance extended slices         | Platform UI/API    | commitments/access-review/exceptions/data-flows              | rows or explicit empty optional-slice state             | customer/access/data-classification/plugin data                    |
| Provenance and verify chain        | Platform UI/API    | `/v1/provenance/changes/{id}`, `/v1/compliance/verify-chain` | lineage, valid chain, hash                              | provenance/audit log                                               |
| Repo RBAC filtering                | Platform/Ask/MCP   | all repo-scoped surfaces                                     | allowed repos visible, denied repos hidden/forbidden    | repo scopes in JWT/ACL                                             |
| Should I ship now?                 | Ask / readiness    | `brain.ask`, readiness gate                                  | ship/no-ship verdict with reasons                       | change, readiness, risk, optional ops/customer                     |
| Why does this code look this way?  | Ask / IDE          | `brain.ask`, `secure_intent`                                 | ADR/RFC/decision/design citations                       | docs/ADR/RFC/decision atoms                                        |
| What broke and blast radius?       | Ask / Slack        | `brain.ask`, `/ask-brain why slow`                           | incident timeline, affected service/customer/SLO        | incident/runtime/deploy/customer/runbook data                      |


## Scenario 1: Ask The Brain - Why Is Release Delayed?

Persona: Engineering manager.

Goal: Understand why a release or change is not ready, without reading PRs and dashboards manually.

Where to test: Platform Ask the Brain UI if available, or `POST /v1/brain/ask`.

Steps:

1. Open the Platform change/release area.
2. Pick a real delayed, blocked, warn, or amber change.
3. Ask: `Why is release $CHANGE_ID delayed and what is blocking it?`
4. Include repo/change context if the UI lets you choose it.
5. Open cited PRs, policies, decisions, or timeline events.

Expected result:

- The answer names the release/change and explains blockers in plain language.
- It cites relevant threats, review gaps, policy decisions, PR events, or runtime/ticket context.
- It includes a `chain_hash` in API output or an audit receipt in UI.
- If optional ticket/runtime data is missing, the answer still explains the core readiness blockers and marks missing data clearly.

Evidence to capture:

- Screenshot of the answer.
- Citations shown in the answer.
- `chain_hash`.
- Link to the change page or readiness page.

If result is empty:

- Missing data: change exists but no blockers, no timeline events, or optional ticket/runtime slices are absent.
- Broken wiring: route returns 503, no `chain_hash`, answer has no citations despite timeline data, or the UI cannot open cited objects.

API helper:

```bash
curl -sS "$BASE_URL/v1/brain/ask" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"question":"Why is release '"$CHANGE_ID"' delayed and what is blocking it?","context":{"change_id":"'"$CHANGE_ID"'"},"explain":true}' | jq
```

## Scenario 2: Ask The Brain - Who Owns A File?

Persona: Developer.

Goal: Find the right person to ask about a file or service.

Where to test: Platform Ask, IDE MCP `brain.ask`, or API.

Steps:

1. Pick a real repo and file path from a current PR or frequently changed service.
2. Ask: `Who owns $FILE in $REPO and who knows this code best?`
3. If using IDE, ask from the repo workspace so repo context is attached.
4. Open the cited reviews, decisions, ADRs, or expertise evidence.

Expected result:

- The answer lists likely owners or experts with confidence/evidence.
- Citations point to commits, reviews, decisions, RFC authors, teams, or expertise atoms.
- It respects repo access: no citations from repos the user cannot access.

Evidence to capture:

- Screenshot or MCP tool output.
- Owner/expert names and cited evidence links.
- `chain_hash`.

If result is empty:

- Missing data: no `PersonAtom`, `TeamAtom`, `ExpertiseAtom`, reviews, decisions, or docs are populated for that file.
- Broken wiring: the same file appears in change history but Ask cannot cite any source, or restricted repo citations leak.

## Scenario 3: Ask The Brain - KEV/CVE Risk By Repo

Persona: Security engineer.

Goal: Check whether a repo has exploitable dependency or vulnerability risk.

Where to test: Platform Ask, MCP `brain.ask`, and MCP `verify_dependencies`.

Steps:

1. Pick a repo with dependency or scanner data.
2. Ask: `What KEV or high EPSS CVE risk exists in $REPO right now?`
3. If adding a dependency, run `verify_dependencies` before install.
4. Open cited CVEs, packages, PRs, or scanner findings.

Expected result:

- The answer identifies CVEs, KEV status, EPSS/ransomware indicators when present.
- It names affected package, repo, PR/change, and suggested remediation.
- `verify_dependencies` includes `brain_context` with org-specific evidence when available.

Evidence to capture:

- Ask answer with `chain_hash`.
- `verify_dependencies` output.
- Links to PR/check/scanner evidence.

If result is empty:

- Missing data: no external-intel, dependency, license, SBOM, or scanner plugin data.
- Broken wiring: SCA reports a known risky dependency but Brain context is always empty for populated repos.

## Scenario 4: Slack `/ask-brain status <service>`

Persona: Engineering lead in Slack.

Goal: Ask for service/change status directly in Slack.

Where to test: Slack channel with the app installed.

Steps:

1. In a channel where the app is installed, run `/ask-brain status $SERVICE`.
2. Confirm Slack returns quickly and does not show a timeout.
3. Open cited links to Platform, PRs, incidents, or policies.
4. Repeat in a thread if thread invocation is supported.

Expected result:

- A substantive answer appears `in_channel`.
- Usage or error messages appear as ephemeral responses.
- The answer references service status, recent changes, risks, or missing-data state.

Evidence to capture:

- Slack permalink.
- Screenshot showing response type/content.
- Any cited Platform or GitHub links.

If result is empty:

- Missing data: service has no recent changes/status/runtime atoms.
- Broken wiring: slash command times out, returns raw JSON, fails signature verification, or never reaches the app.

## Scenario 5: Slack `/ask-brain why slow <service>`

Persona: On-call engineer.

Goal: Ask why a service is slow and what changed recently.

Where to test: Slack `/ask-brain`.

Steps:

1. Pick a service with runtime/incident data if available.
2. Run `/ask-brain why slow $SERVICE`.
3. If the org has no runtime plugin, run the same command anyway and verify the fallback message is clear.
4. Open cited incidents, deploys, alerts, SLOs, or runbooks.

Expected result:

- With runtime data: answer mentions recent alerts/errors/SLO burn/deploys and likely blast radius.
- Without runtime data: answer says runtime data is not populated and falls back to recent changes or policies.
- It should not pretend to know latency or incidents when those atoms are absent.

Evidence to capture:

- Slack permalink.
- Incident/runbook/deploy links.
- Missing-data fallback text, if runtime plugins are absent.

If result is empty:

- Missing data: no `IncidentAtom`, `RuntimeErrorAtom`, `AlertAtom`, `SloBudgetAtom`, `PerformanceAtom`, `RunbookAtom`, or deploy atoms.
- Broken wiring: runtime atoms exist in timeline/API but Slack answer ignores them.

## Scenario 6: Slack Reactions Feedback

Persona: Any Slack user.

Goal: Validate that reactions become feedback signals for future Brain answers.

Where to test: Slack message generated by `/ask-brain`.

Steps:

1. Run a Slack ask that returns a substantive answer.
2. Add a positive reaction, such as thumbs-up, and a negative reaction on another answer if appropriate.
3. Wait for Slack event processing.
4. Ask a related question later and check whether prior feedback is visible in Brain evidence or audit traces if the UI exposes it.

Expected result:

- The Slack event is accepted without errors.
- Feedback is ingested as a feedback/discussion signal when reaction ingestion is enabled.
- No source message content leaks outside authorized channels.

Evidence to capture:

- Slack message permalink.
- Reaction timestamp/screenshot.
- Any Platform/Brain feedback trace if visible.

If result is empty:

- Missing data: no reaction event delivered or reaction scopes are absent.
- Broken wiring: app receives events but never persists feedback, or reactions fail after `BRAIN_SLACK_REACTIONS=true`.

## Scenario 7: IDE/MCP `secure_intent`

Persona: Developer using an IDE agent.

Goal: Get Brain-informed security context before planning a change.

Where to test: MCP client / IDE flow.

Steps:

1. Start a task that touches auth, data, external systems, dependencies, state, or user input.
2. Call `secure_intent` with a concise task description and file basenames.
3. Review the returned threat surface, required controls, project rules, defaults, and `context_id`.
4. Confirm Brain context appears when relevant data exists.

Expected result:

- Tool returns a structured brief and `context_id`.
- It includes Brain context from org policy, historical decisions, architecture rules, or relevant risks when available.
- A governance trace is emitted with surface `mcp.secure_intent`.

Evidence to capture:

- MCP output JSON.
- `context_id`.
- Later governance trace/timeline evidence.

If result is empty:

- Missing data: no policies/rules/decision context for the repo.
- Broken wiring: `context_id` missing, MCP tool unavailable, or governance traces never appear after a successful call.

## Scenario 8: IDE/MCP `secure_plan_check`

Persona: Developer or coding agent.

Goal: Validate that a plan includes required controls before code is written.

Where to test: MCP client / IDE flow.

Steps:

1. Use the `context_id` from `secure_intent`.
2. Draft a real implementation plan.
3. Call `secure_plan_check` with the plan and `context_id`.
4. If status is missing or insecure, revise the plan and rerun.

Expected result:

- Status is `complete`, `warn`, or `insecure` with specific missing/insecure controls.
- It cites or references applicable controls/patterns when available.
- A governance trace is emitted with the same `context_id`.

Evidence to capture:

- MCP output.
- `context_id`.
- Before/after plan if remediation was needed.

If result is empty:

- Missing data: no policy controls exist for that task/repo.
- Broken wiring: tool cannot link to the prior `context_id`, always returns generic output, or no trace is created.

## Scenario 9: IDE/MCP `secure_diff_review`

Persona: Developer before finalizing a diff.

Goal: Review the actual diff against Brain-informed security and policy context.

Where to test: MCP client / IDE flow.

Steps:

1. Make or select a real diff.
2. Call `secure_diff_review` with the unified diff and prior `context_id`.
3. If verdict is `block`, apply the suggested revision and rerun.
4. Check whether findings reference policies, prior incidents, ADRs, or data classifications when applicable.

Expected result:

- Verdict is `ok`, `warn`, or `block`.
- Findings are actionable and scoped to changed code.
- Governance trace includes verdict, finding count, and categories.

Evidence to capture:

- MCP output.
- Diff hash or PR link.
- Governance trace or change timeline entry.

If result is empty:

- Missing data: no relevant policies/threat history for the changed files.
- Broken wiring: `BRAIN_IDE_GUIDANCE=true` and policy data exists, but response never includes Brain context or emits trace.

## Scenario 10: MCP `verify_dependencies`

Persona: Developer or agent adding a dependency.

Goal: Check dependencies before installation.

Where to test: MCP client / IDE flow.

Steps:

1. Before installing, identify the exact package names and versions/specifiers.
2. Call `verify_dependencies` with `source: "mcp"`, install command, package manager, packages, and repo context.
3. If verdict is `warn` or `block`, follow safer versions/alternatives if provided.
4. Confirm `brain_context` includes org-specific dependency/intel evidence when available.

Expected result:

- Verdict is allow/warn/block.
- Risky packages list reason codes and safer versions/alternatives when known.
- `brain_context.items_count` or equivalent context is non-zero when external intel/license/SBOM data exists.
- Governance trace is emitted.

Evidence to capture:

- MCP output JSON.
- Original install command.
- Remediated install command if changed.

If result is empty:

- Missing data: public SCA sources or Brain external intel are absent/unreachable.
- Broken wiring: MCP SCA enabled but tool is not registered, or populated Brain intel never appears in `brain_context`.

## Scenario 11: MCP `report_agent_trace`

Persona: Developer using an AI coding agent.

Goal: Report line-level AI attribution after a commit.

Where to test: MCP client / IDE flow.

Steps:

1. Complete a real agent-assisted change.
2. Commit or prepare the commit metadata.
3. Call `report_agent_trace` with `conversation_id`, `repo_name`, `commit_sha`, optional `pr_number`, and file attribution entries.
4. Open metrics, provenance, or governance views that show AI attribution if available.

Expected result:

- Tool returns `ok: true` and an inserted count.
- Attribution is linked to repo/commit/PR.
- Governance trace is emitted and Brain receives a content-free IDE envelope.

Evidence to capture:

- MCP output.
- Commit SHA.
- Metrics/provenance screenshot if visible.

If result is empty:

- Missing data: no committed files or attribution entries were sent.
- Broken wiring: insertion succeeds but no governance trace or Brain IDE signal is emitted.

## Scenario 12: GitHub PR Comment And `cognitivtrust/pr-analysis` Check

Persona: PR author or reviewer.

Goal: Validate that Brain context appears where developers already review code.

Where to test: GitHub PR page and Platform PR analysis view.

Steps:

1. Open a real PR in a repo connected to the GitHub app.
2. Trigger or wait for PR analysis.
3. Look for the `cognitivtrust/pr-analysis` check.
4. Open the Brain Trust Score comment.
5. Confirm sections are actionable: readiness score, linked work, threats, policy checks, supply chain, design context, and test/performance/cost if populated.

Expected result:

- Check status is green/yellow/red or equivalent success/warn/fail.
- Comment includes a Brain Trust Score and concrete reasons.
- Findings cite files, policies, ADRs, CVEs, tickets, or previous PRs when data exists.
- Empty Brain context is rendered as a clear "no Brain context available" state, not a crash.

Evidence to capture:

- PR URL.
- Check URL/name/status.
- PR comment URL.
- Screenshot of key sections.

If result is empty:

- Missing data: GitHub webhook has not produced change atoms or PR analysis has not run yet.
- Broken wiring: GitHub app receives webhook but no check/comment is posted, or Brain bundle exists but comment omits it.

## Scenario 13: Release Readiness Page And Gate Endpoint

Persona: Release manager.

Goal: Decide whether a change can ship.

Where to test: Platform release readiness page and `/v1/governance/changes/{change_id}/readiness-gate`.

Steps:

1. Open the readiness page for the selected change.
2. Review score, band, component breakdown, blockers, and gate table.
3. Open drill-down links for threats, reviews, decisions, similar changes, operating window, customer impact, or commitments.
4. Call the readiness-gate endpoint to capture the machine verdict.

Expected result:

- UI shows green/yellow/red or ready/warn/blocked state.
- Endpoint returns a consolidated yes/no/warn verdict with reasons.
- Optional gates show populated rows or a clear not-enough-data state.

Evidence to capture:

- Readiness page screenshot.
- API response.
- Links to blocker evidence.

If result is empty:

- Missing data: no change timeline, no readiness components, or optional gate atoms absent.
- Broken wiring: change list works but readiness endpoint returns disabled/unavailable for the same user.

API helper:

```bash
curl -sS "$BASE_URL/v1/governance/changes/$CHANGE_ID/readiness-gate" \
  -H "Authorization: Bearer $TOKEN" | jq
```

## Scenario 14: Compliance Dashboard Evidence, Coverage, And Gaps

Persona: Compliance officer or auditor.

Goal: Verify controls, evidence, gaps, exports, and audit receipts from real Brain data.

Where to test: Platform compliance dashboard and `/v1/compliance/*`.

Steps:

1. Open the compliance dashboard.
2. Select a framework such as SOC2, ISO 27001, or EU AI Act.
3. Review coverage percentage, control rows, gaps, evidence bundles, and chain/audit widgets.
4. Download/export evidence if the UI supports it.
5. Ask a compliance NL question such as: `What controls have gaps for auth-service?`

Expected result:

- Coverage and evidence rows are tied to real decisions, reviews, provenance, threats, or policies.
- Gaps are specific and actionable.
- Export produces supported formats (`json`, `csv`, or `html` through current Brain proxy).
- Responses include `chain_hash` where applicable.

Evidence to capture:

- Dashboard screenshot.
- Downloaded evidence file or export response.
- `chain_hash`.
- NL answer screenshot.

If result is empty:

- Missing data: no compliance evidence atoms or framework mapping for the selected period.
- Broken wiring: compliance flag enabled but every endpoint returns 503, or dashboard cannot render valid API responses.

## Scenario 15: Compliance Commitments, Access Review, Exceptions, Data Flows

Persona: Compliance officer, security admin, or privacy reviewer.

Goal: Validate extended compliance slices and distinguish missing optional plugins from broken UI.

Where to test: Compliance dashboard tiles and `/v1/compliance/commitments`, `/access-review`, `/exceptions`, `/data-flows`.

Steps:

1. Open customer commitments. Filter by customer if known.
2. Open access review for the last 90 days with a 60-day unused threshold.
3. Open active policy exceptions.
4. Open data flows for `pii`, `phi`, or `pci` if those classifications exist.
5. Capture whether each tile is populated or explicitly empty.

Expected result:

- Commitments show customer, title, evidence status, due dates, and evidence links when customer plugins are populated.
- Access review shows grants, JIT access, and suggested revocations when access/cloud-audit plugins are populated.
- Exceptions show policy, approver, scope, expiry, and source system when governance exception data exists.
- Data flows show classification, owner, services, and evidence source when data-classification atoms exist.
- Empty optional slices are labeled as no data, not broken.

Evidence to capture:

- Screenshots of all four tiles.
- API counts and `chain_hash`.
- Any CSV/JSON export.

If result is empty:

- Missing data: optional plugins are not installed or have not emitted those atom families.
- Broken wiring: API has non-zero counts but UI shows blank, or UI errors instead of rendering empty state.

## Scenario 16: Provenance Page And Verify Chain

Persona: Auditor, security engineer, or incident reviewer.

Goal: Verify the tamper-evident lineage for a real change.

Where to test: Platform provenance page and API.

Steps:

1. Open provenance for `$CHANGE_ID`.
2. Review lineage: change, decisions, policies, reviews, agents, outcomes, and evidence.
3. Run audit chain verification.
4. Confirm the verification itself produces or returns a chain receipt.

Expected result:

- Provenance page shows a lineage graph or timeline.
- API returns lineage items for the change.
- Verify-chain returns `valid: true`, row counts, and `chain_hash` / `verified_chain_hash`.
- Any chain breaks are explicit and actionable.

Evidence to capture:

- Provenance screenshot.
- Verify-chain API response.
- `chain_hash` and `verified_chain_hash`.

If result is empty:

- Missing data: no provenance atoms/audit rows for that change.
- Broken wiring: change timeline exists but provenance route is empty or repo access checks are inconsistent.

API helper:

```bash
curl -sS "$BASE_URL/v1/provenance/changes/$CHANGE_ID?explain=true" \
  -H "Authorization: Bearer $TOKEN" | jq

curl -sS -X POST "$BASE_URL/v1/compliance/verify-chain" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{}' | jq
```

## Scenario 17: Repo RBAC - Restricted User Sees Only Allowed Repos

Persona: Restricted developer.

Goal: Prove Brain citations and tools respect repo scopes.

Where to test: Platform UI, Ask, MCP `brain.ask`, governance changes, provenance.

Steps:

1. Sign in as a user with limited repo access.
2. Open governance changes and note visible repos.
3. Ask a broad question: `What changed this week that I missed?`
4. Ask about an allowed repo and then a denied repo.
5. Try opening a denied repo's change/provenance URL directly if you have a known ID.

Expected result:

- Allowed repos are visible.
- Denied repos are hidden or return forbidden/empty according to the surface.
- Ask citations include only allowed repos.
- MCP `brain.ask` returns a structured forbidden message when context repo is outside scope.
- Admin or all-access users may see broader data; record which persona is used.

Evidence to capture:

- User identity/role, without exposing secrets.
- Screenshots of visible changes.
- Ask answer citations.
- Denied-repo response.

If result is empty:

- Missing data: restricted user has no repo scopes at all.
- Broken wiring: denied repo data appears in citations, or allowed repo data is hidden for a correctly scoped user.

## Scenario 18: Cross-Layer Wow - "Should I Ship Now?"

Persona: Engineer about to deploy.

Goal: Get a single ship/no-ship answer that fuses readiness, risk, operations, customer, and compliance data.

Where to test: Ask the Brain and release readiness page.

Steps:

1. Pick a change near deployment.
2. Ask: `Should I ship $CHANGE_ID now?`
3. Open the readiness page and compare the answer to gate details.
4. Check whether runtime, on-call, SLO, capacity, canary, customer, and commitment sections are populated or marked missing.

Expected result:

- Answer gives a clear recommendation: ship, wait, ship with conditions, or blocked.
- Reasons are ranked and cited.
- Optional data changes the recommendation when present, but missing optional data is disclosed.
- `chain_hash` is present.

Evidence to capture:

- Ask answer.
- Readiness screenshot.
- Gate endpoint response.

If result is empty:

- Missing data: selected change lacks readiness and optional operation/business atoms.
- Broken wiring: readiness endpoint has reasons but Ask does not use them.

## Scenario 19: Cross-Layer Wow - "Why Does This Code Look This Way?"

Persona: New developer.

Goal: Understand design history without knowing who to ask.

Where to test: Ask the Brain, IDE `brain.ask`, or IDE guidance.

Steps:

1. Pick a confusing real file or pattern.
2. Ask: `Why does $FILE in $REPO look this way? What decisions or ADRs explain it?`
3. Open cited ADRs, RFCs, documents, decisions, discussions, or meeting decisions.
4. If in IDE, start a task touching that file and verify `secure_intent` includes relevant rules/history.

Expected result:

- Answer cites design artifacts or decisions when they exist.
- It distinguishes accepted patterns from old/overridden decisions.
- If docs plugins are not populated, it says no ADR/RFC/document atoms were found and falls back to decisions/reviews if available.

Evidence to capture:

- Ask answer and citations.
- Links to ADR/RFC/docs.
- IDE/MCP output if used.

If result is empty:

- Missing data: docs/ADR/RFC/meeting-decision atoms are absent.
- Broken wiring: docs exist in Brain but Ask cannot retrieve or cite them.

## Scenario 20: Cross-Layer Wow - "What Broke And What's The Blast Radius?"

Persona: On-call engineer or incident commander.

Goal: Fuse runtime, recent changes, deploys, customers, commitments, and runbooks.

Where to test: Ask the Brain, Slack `/ask-brain why slow`, incident page if available.

Steps:

1. Pick a real service with runtime or incident data.
2. Ask: `What just broke in $SERVICE and what is the blast radius?`
3. Compare the answer with Slack `why slow`.
4. Open cited deploys, incidents, alerts, SLOs, customer impacts, commitments, runbooks, and postmortems.

Expected result:

- With runtime data, the answer gives probable cause, timeline, affected services, customer/SLO impact, and first actions.
- With no runtime plugins, it clearly says runtime data is unavailable and falls back to recent changes and known risks.
- It cites every major claim.

Evidence to capture:

- Ask/Slack answer.
- Incident/deploy/runbook links.
- Chain hash or Slack permalink.

If result is empty:

- Missing data: no runtime/alert/incident/deploy/customer/runbook atoms.
- Broken wiring: runtime atoms exist but the answer ignores them or claims there is no data.

## Real Data Coverage Checklist

Mark each family as populated, empty by design, or not installed. This checklist is the fastest way to explain why a scenario did or did not produce a rich answer.

- Change
- Decision
- Review
- Threat
- Policy
- GovernanceTrace
- Provenance
- Agent
- Discussion
- ExternalIntel
- ArchitectureRule
- DefensiveTechnique
- Ticket
- ADR/RFC/Document
- Incident/Runtime/Alert/SLO
- Customer/Commitment
- AccessGrant/JIT/PermissionRequest
- Deploy/Release/Rollback/CiRun
- DataClassification/PolicyException/SecretLeak/License/SBOM
- Expertise/Presence/LiveActivity

Suggested notation for test notes:

- `P`: populated with real data.
- `E`: empty, no plugin/data installed.
- `F`: feature flag disabled.
- `R`: RBAC filtered for this user.
- `B`: broken wiring suspected.

## 60-Minute Stakeholder Demo Script

Use this when you need to show the system live instead of executing every scenario in the full matrix. It assumes discovery is complete and all variables in the demo data sheet are known.

### Act 1 - Brain Answers From Real Org Data (10 minutes)

Primary path: Platform Ask UI.

Postman fallback: `POST /v1/brain/ask`.

1. Ask: `Why is release {{CHANGE_ID}} delayed?`
2. Show the answer, citations, and `chain_hash`.
3. Open one citation in the UI.
4. Say what data was used: change, review, policy, threat, provenance, optional ticket/runtime if available.

Pass signal:

- The answer is useful without explaining Brain internals.
- It cites real objects the audience recognizes.
- It does not cite denied repos for the restricted user.

### Act 2 - Release Owner Decides If It Can Ship (8 minutes)

Primary path: Release readiness or change page.

Postman fallback: `GET /v1/governance/changes/{{CHANGE_ID}}/readiness-gate`.

1. Open the change.
2. Show readiness band and the 4 component breakdown.
3. Show any gate panels: operating window, customer impact, commitments, performance, canary.
4. If a panel is empty, call out the missing source plugin honestly.

Pass signal:

- UI and Postman verdict agree.
- Empty optional sections are clear missing-data states, not errors.

### Act 3 - Developer Uses Cursor/MCP Before PR (12 minutes)

Primary path: Cursor workspace `/Users/jimiljoshi/work`.

Postman fallback: `/v1/mcp_security/intent`, `/plan_check`, `/diff_review`, `/verify_dependencies`.

1. In Cursor, ask: `Before I change auth flow, check Brain for security, policy, ownership, and prior decisions.`
2. Show `secure_intent` result and keep the returned `context_id`.
3. Ask Cursor to draft a plan and run `secure_plan_check`.
4. Apply or describe a small diff, then run `secure_diff_review`.
5. If dependencies changed, run `verify_dependencies`.

Pass signal:

- MCP results include Brain context, not generic advice only.
- Plan/diff feedback references policies, threats, ADRs, patterns, decisions, or missing-data states.
- A governance trace is created for the verdict.

### Act 4 - PR Reviewer Sees Brain In GitHub (8 minutes)

Primary path: GitHub PR page.

Postman fallback: change/PR API plus saved PR comment/check evidence.

1. Open the PR for `{{PR_NUMBER}}`.
2. Show `cognitivtrust/pr-analysis`.
3. Show Brain Trust Score and sections that are populated: linked work, threats, supply chain, policy, performance, cost, design context.
4. Show the exact remediation text if a finding exists.

Pass signal:

- The PR check is green/yellow/red.
- The comment is actionable and grounded in real org context.

### Act 5 - On-Call Or Team Member Asks In Slack (8 minutes)

Primary path: Slack.

Postman fallback: `POST /v1/brain/ask` with equivalent question and Slack context fields.

1. Run `/ask-brain status {{SERVICE}}`.
2. If runtime data exists, run `/ask-brain why slow {{SERVICE}}`.
3. React with 👍 or 👎 to the Brain bot response.
4. Capture the Slack permalink.

Pass signal:

- Slash command returns a Slack-native response.
- It cites real changes/findings, or clearly says runtime data is not connected.
- Reaction feedback is accepted.

### Act 6 - Auditor Verifies Evidence (10 minutes)

Primary path: Compliance dashboard and provenance page.

Postman fallback: `/v1/compliance/*`, `/v1/provenance/changes/{{CHANGE_ID}}`, `/v1/compliance/verify-chain`.

1. Open compliance coverage.
2. Show evidence/gaps.
3. Open commitments/access-review/exceptions/data-flows if populated.
4. Open provenance for the change.
5. Verify the audit chain.

Pass signal:

- Evidence can be downloaded/exported in supported formats.
- Provenance shows AI actions, human oversight, policy ids, and outcome strip when data exists.
- Verify-chain returns valid or a clear break list.

### Act 7 - RBAC Proof (4 minutes)

Primary path: UI in two browser sessions.

Postman fallback: same Ask/readiness request with `ADMIN_TOKEN` and `RESTRICTED_TOKEN`.

1. As admin, ask about `{{REPO}}` and `{{DENIED_REPO}}`.
2. As restricted user, ask the same broad question.
3. Compare citations and repo lists.

Pass signal:

- Restricted user sees only allowed repos.
- Answers do not leak citation headlines, atom ids, or URLs from denied repos.

## PASS Criteria

Use these criteria to decide whether the real-data E2E run passes.

- The 15 coworker questions produce sourced, cited answers or clearly marked missing-data messages:
  - Why did we choose this design?
  - Who knows this code best?
  - What just broke and is it me?
  - Should I ship now?
  - Who is the customer impact?
  - Is this PR safe?
  - What are we committed to and where is the proof?
  - Who has access and why?
  - What did this org decide about pattern X?
  - What is the cost of this change/repo/PR?
  - Are we on track for the quarter?
  - What policies are at risk right now?
  - Who is available to help me with this?
  - Has the team done something like this before?
  - What changed this week that I missed?
- Every Ask response has a non-empty `chain_hash`, unless the feature is disabled and the response explicitly says so.
- Every citation respects `repo_scopes`; restricted users do not see denied repo data.
- MCP tools include Brain context where relevant and create governance traces.
- Slack slash command parses `/ask-brain` requests and returns responses as `in_channel` for substantive answers or ephemeral for usage/errors.
- Slack feedback/reactions are ingested when reactions are enabled.
- PR checks show green/yellow/red or equivalent and include actionable sections.
- Release readiness page and readiness-gate endpoint agree on the main verdict.
- Compliance pages can show evidence/coverage/gaps and download/export supported evidence formats.
- Provenance pages can show lineage and verify/download chain evidence.
- Optional-plugin scenarios show clear missing-data states instead of false positives.

## Troubleshooting

### Feature Returns Empty

Check in this order:

1. Feature flag: confirm the relevant `BRAIN_*` flag is enabled.
2. User access: confirm the tester's `repo_scopes` include the repo.
3. Real data: confirm the relevant atom family exists for the repo/change/service.
4. Optional plugin: confirm whether the source plugin is installed and has emitted data.
5. Time window: widen from `30d` to `90d` or `180d`.
6. Surface mismatch: compare UI result with direct API output.

Empty with `count: 0` usually means missing data. HTTP 503 with `feature_disabled` means setup/flag. Forbidden or hidden data usually means RBAC.

### `chain_hash` Missing

- Confirm `BRAIN_ENABLED=true`, `BRAIN_ASK_ENABLED=true`, and the request is going through Platform `/v1/brain/ask`.
- Confirm the route is not returning a disabled/unavailable envelope.
- Confirm the answer is not from an old UI path that bypasses Ask.
- Check audit-chain/provenance services if compliance/provenance hashes are also missing.

### Slack Command Not Working

- Slash commands are form-encoded. Confirm the route parses the form payload, not only JSON.
- Confirm Slack signing secret matches `SLACK_SIGNING_SECRET`.
- Confirm command is exactly `/ask-brain`.
- Confirm app scopes include `commands`, `chat:write`, channel history/read scopes, reaction scopes if testing reactions, and relevant user/team scopes.
- Confirm the app is installed in the channel or can post publicly/private as configured.
- Usage/errors should be ephemeral; substantive answers should be `in_channel`.

### GitHub Check Missing

- Confirm GitHub app is installed on the repo.
- Confirm webhook secret and delivery status in GitHub.
- Confirm app permissions include checks/statuses, pull requests, contents/metadata as required by the deployment.
- Confirm `BRAIN_PR_ANALYSIS=true`.
- Confirm workers are running for the analysis queue.
- Confirm PR analysis can find a project/repo mapping and head SHA.
- Look for `cognitivtrust/pr-analysis` separately from any advisory verification check.

### MCP Tool Missing Context

- Confirm MCP gateway is connected to the authenticated Platform session.
- Confirm `MCP_SECURITY_V1_ENABLED=true`.
- Confirm `BRAIN_IDE_GUIDANCE=true` for IDE guidance context.
- Confirm repo paths are present and normalized.
- Preserve and reuse `context_id` from `secure_intent` into `secure_plan_check` and `secure_diff_review`.
- For dependency checks, confirm `MCP_SECURITY_SCA_ENABLED=true`.
- For direct Brain tools, confirm `BRAIN_DIRECT_TOOLS_ENABLED=true` only if your environment intentionally exposes them.

### RBAC Surprising Results

- Confirm the tester is not an admin or all-access user.
- Inspect token claims for `repo_access_mode` and `repo_scopes`.
- Confirm Platform repo ACLs match expected access.
- Confirm Brain-side `BRAIN_REPO_RBAC_ENFORCE=true`.
- Remember that some gateway paths fail open only when repo cannot be resolved, but Brain and Platform should still enforce defensively.
- Ask broad questions and inspect citations, not just visible repo lists.

### Runtime Or Customer Sections Empty

- Runtime, incident, alert, SLO, performance, on-call, customer, commitment, access, and docs slices depend on optional source plugins.
- If the plugin is not installed, the correct result is a clear missing-data message.
- If the plugin is installed, verify raw events are arriving, extractors are running, and atoms appear in timelines or Ask citations.

## Appendix: Helpful Endpoint And Curl Examples

Set variables:

```bash
export BASE_URL="http://localhost:8000"
export TOKEN="<platform-jwt>"
export ORG_ID="1"
export REPO="owner/repo"
export PR_NUMBER="123"
export CHANGE_ID="chg_or_PR_id"
export SERVICE="auth-service"
```

Ask the Brain:

```bash
curl -sS "$BASE_URL/v1/brain/ask" \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "question": "Should I ship now?",
    "context": {"repo": "'"$REPO"'", "change_id": "'"$CHANGE_ID"'"},
    "budget_tokens": 4000,
    "explain": true
  }' | jq
```

List recent changes:

```bash
curl -sS "$BASE_URL/v1/governance/changes/recent?limit=20" \
  -H "Authorization: Bearer $TOKEN" | jq
```

Change timeline and graph:

```bash
curl -sS "$BASE_URL/v1/governance/changes/$CHANGE_ID/timeline" \
  -H "Authorization: Bearer $TOKEN" | jq

curl -sS "$BASE_URL/v1/governance/changes/$CHANGE_ID/graph?limit=120" \
  -H "Authorization: Bearer $TOKEN" | jq
```

Readiness gate:

```bash
curl -sS "$BASE_URL/v1/governance/changes/$CHANGE_ID/readiness-gate" \
  -H "Authorization: Bearer $TOKEN" | jq
```

Compliance coverage, evidence, gaps, export:

```bash
curl -sS "$BASE_URL/v1/compliance/coverage?framework=soc2&since=90d&remediation=true" \
  -H "Authorization: Bearer $TOKEN" | jq

curl -sS "$BASE_URL/v1/compliance/evidence" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"framework":"soc2","scope":"org-wide","period":"90d"}' | jq

curl -sS "$BASE_URL/v1/compliance/gaps-detail" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"framework":"soc2","since":"90d"}' | jq

curl -sS "$BASE_URL/v1/compliance/export" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"framework":"soc2","scope":"org-wide","period":"90d","format":"json","narratives":true,"remediation":true}' | jq
```

Compliance extended slices:

```bash
curl -sS "$BASE_URL/v1/compliance/commitments" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"period":"90d"}' | jq

curl -sS "$BASE_URL/v1/compliance/access-review" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"period":"90d","unused_threshold_days":60}' | jq

curl -sS "$BASE_URL/v1/compliance/exceptions" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"framework":"soc2","include_expired":false}' | jq

curl -sS "$BASE_URL/v1/compliance/data-flows" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"classification":"pii"}' | jq
```

Compliance natural-language ask:

```bash
curl -sS "$BASE_URL/v1/compliance/ask" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"question":"Which SOC2 controls have the most evidence gaps for auth-service?","framework":"soc2"}' | jq
```

Provenance and verify chain:

```bash
curl -sS "$BASE_URL/v1/provenance/changes/$CHANGE_ID?explain=true" \
  -H "Authorization: Bearer $TOKEN" | jq

curl -sS -X POST "$BASE_URL/v1/compliance/verify-chain" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{}' | jq
```

MCP security HTTP equivalents:

```bash
curl -sS "$BASE_URL/v1/mcp_security/intent" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"task":"Add OAuth callback validation for tenant login","files_touched":["auth.py","callbacks.py"],"repo_signals":{"repo":"'"$REPO"'"}}' | jq

curl -sS "$BASE_URL/v1/mcp_security/plan_check" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"context_id":"<context-id-from-secure-intent>","plan":"Validate state, bind tenant id to session, reject mismatched redirect URI, add audit log."}' | jq

curl -sS "$BASE_URL/v1/mcp_security/diff_review" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"context_id":"<context-id-from-secure-intent>","diff":"diff --git a/auth.py b/auth.py\n..."}' | jq

curl -sS "$BASE_URL/v1/mcp_security/verify_dependencies" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
    "source":"mcp",
    "install_command":"npm install lodash@4.17.21",
    "package_manager":"npm",
    "packages":[{"ecosystem":"npm","name":"lodash","requested_specifier":"4.17.21","dependency_group":"runtime"}],
    "project_context":{"repo_full_name":"'"$REPO"'","branch":"main"}
  }' | jq
```

Agent trace HTTP equivalent:

```bash
curl -sS "$BASE_URL/v1/metrics/agent-trace" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
    "conversation_id":"cursor-session-123",
    "repo_name":"'"$REPO"'",
    "commit_sha":"abcdef1234567890",
    "pr_number":'"$PR_NUMBER"',
    "files":[{"file_path":"src/auth.py","start_line":10,"end_line":42,"contributor_type":"ai","model_id":"agent"}]
  }' | jq
```

Slack slash command examples:

```text
/ask-brain status auth-service
/ask-brain why slow checkout-service
/ask-brain who owns api/auth.py
/ask-brain should I ship PR 123?
```

Existing smoke scripts for operator-assisted validation:

```bash
PLATFORM_BASE="$BASE_URL" PLATFORM_JWT="$TOKEN" scripts/smoke-brain-ask.sh
PLATFORM_BASE="$BASE_URL" PLATFORM_JWT="$TOKEN" BRAIN_JWT="$BRAIN_TOKEN" scripts/smoke-compliance-provenance.sh --no-up
```

Use these scripts as smoke coverage, not as a replacement for the end-user scenarios above. They verify endpoint reachability and contract shape; this guide verifies real user value on real Brain data.