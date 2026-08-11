# Brain Real-Data API Scenario Guide

Use this guide with `docs/postman/Brain-Context-Contract-Platform.postman_collection.json`.

The live customer demo should use Cursor MCP prompts from `docs/brain-real-data-e2e-test-guide.md`. This document is for API validation, regression testing, and changing request bodies to exercise multiple real-data scenarios.

## Setup

Import these two files into Postman:

- `docs/postman/Brain-Context-Contract-Platform.postman_collection.json`
- `docs/postman/Brain-Context-Contract-Platform.postman_environment.json`

Set environment variables:

- `base_url`: `https://localhost/api`
- `token`: a valid Platform JWT
- `change_id`: start with `chg_brain_security_test_001`
- `repo`: start with `cognitivtrust/platform`
- `framework`: start with `soc2`
- `since`: start with `90d`
- `npm_package`: start with `lodash`
- `npm_version`: start with `4.17.20`

Verified real-data baseline:

- `chg_brain_security_test_001` is blocked.
- Ask returned `strategy_used=change_view`, `intent=change_why`, `82` citations, and a `sha256:` receipt hash.
- Change graph returned `83` nodes and `162` edges.
- SOC2 coverage returned `29.41%`, `17` controls, `5` fully compliant controls, and `213` gaps.
- `lodash@4.17.20` dependency verification returned `verdict=block`.

## How To Find More Real Data

Run `Changes — Recent` first:

```http
GET {{base_url}}/v1/governance/changes/recent?limit=20
```

Pick different `change_id` values from the response and update the environment variable. Good baseline IDs observed in this graph:

- `chg_brain_security_test_001`
- `chg_test_pr4_risky`
- `chg_test_pr3_clean`
- `chg_staging_config_infra`
- `chg_demo_1778830365`
- `chg_8a2f`

Use `chg_brain_security_test_001` for the main customer story because it has real risk evidence.

## Scenario Matrix

### Scenario 1: Blocked Change Explanation

Request:

```http
POST {{base_url}}/v1/brain/ask
```

Body:

```json
{
  "question": "Why is {{change_id}} blocked?",
  "context": {
    "change_id": "{{change_id}}"
  },
  "explain": true
}
```

Change these fields:

- `change_id`: Use another ID from `Changes — Recent`.
- `question`: Use "Why is this delayed?", "What are the top blockers?", or "What should the owner do next?"

Expected:

- `strategy_used` should usually be `change_view` for "why/blocked/change" questions.
- `citations` should be non-empty for populated changes.
- `chain_hash` should be non-empty.
- Empty or sparse citations mean the selected change has little graph evidence.

### Scenario 2: Ship-Now Readiness

Request:

```http
POST {{base_url}}/v1/brain/ask
```

Body:

```json
{
  "question": "Can we ship {{change_id}} now? Explain release readiness, security blockers, missing operating signals, and next actions.",
  "intent_hint": "ship_now",
  "context": {
    "change_id": "{{change_id}}",
    "repo": "{{repo}}"
  },
  "explain": true
}
```

Change these fields:

- `change_id`: Try blocked and warn changes.
- `repo`: Set a real repo from the change if available.

Expected:

- Response should summarize known blockers.
- Missing optional operating slices should be described as missing/unknown, not passed.
- `fallback_path` may mention route/fallback details.

### Scenario 3: Compliance Readiness Via Ask

Request:

```http
POST {{base_url}}/v1/brain/ask
```

Body:

```json
{
  "question": "Are we SOC2 ready based on the real evidence in Brain? Summarize coverage, major gaps, and missing evidence.",
  "intent_hint": "compliance_evidence",
  "context": {
    "repo": "{{repo}}"
  },
  "explain": true
}
```

Change these fields:

- `framework`: This body uses the router hint only. Use the compliance coverage endpoint for exact framework switching.
- `question`: Try "What are our biggest SOC2 gaps?" or "What evidence should an auditor see?"

Expected:

- If compliance NL is configured, response should include compliance evidence.
- If degraded, validate the same topic with `Compliance — Coverage`.

### Scenario 4: Change Graph

Request:

```http
GET {{base_url}}/v1/governance/changes/{{change_id}}/graph?limit=200
```

Change these fields:

- `change_id`: Use each candidate from `Changes — Recent`.
- `limit`: Try `50`, `100`, `200`.

Expected:

- Populated changes return non-empty `nodes` and `edges`.
- For `chg_brain_security_test_001`, verified graph size is `83` nodes and `162` edges.
- Node types should include change/security/code/dependency/review-related data when present.

### Scenario 5: Release Readiness Gates

Request:

```http
GET {{base_url}}/v1/governance/changes/{{change_id}}/readiness-gate
```

Expected:

- Response includes the 7 gates: `TimeWindow`, `OnCall`, `Capacity`, `SloBudget`, `CustomerCommitment`, `Canary`, `Performance`.
- In the verified graph, optional operating gates returned `unknown` because those plugin signals were not populated.
- Treat `unknown` as an honest missing-data result, not a product failure.

### Scenario 6: Provenance Receipt

Request:

```http
GET {{base_url}}/v1/provenance/changes/{{change_id}}?explain=true
```

Expected:

- `chain_hash` should be non-empty.
- `change.change_id` should match the selected change.
- `outcome_strip.status=empty` means deploy/release/outcome data is not available for that change.

### Scenario 7: SOC2 Coverage

Request:

```http
GET {{base_url}}/v1/compliance/coverage?framework={{framework}}&since={{since}}&remediation=true&executive=true
```

Change these fields:

- `framework`: Try `soc2`, `iso_27001`, `eu_ai_act` if supported by graph/control map.
- `since`: Try `30d`, `90d`, `180d`.
- `remediation`: Try `true` and `false`.
- `executive`: Try `true` and `false`.

Expected:

- For verified SOC2 baseline: `overall_coverage_pct=29.41`, `total_controls=17`, `gap_count=213`.
- `chain_hash` should be non-empty when evidence exists.
- Controls with `total_records=0` indicate missing evidence data for that control.

### Scenario 8: Commitments, Access Review, Exceptions, Gaps Detail, Data Flows

These are APIs we built for expanded compliance/dashboard coverage. They can return valid empty envelopes when the corresponding plugin data is not populated.

Commitments:

```json
{
  "period": "{{since}}"
}
```

Access review:

```json
{
  "period": "{{since}}",
  "unused_threshold_days": 60
}
```

Exceptions:

```json
{
  "framework": "{{framework}}",
  "include_expired": false
}
```

Gaps detail:

```json
{
  "framework": "{{framework}}",
  "since": "{{since}}"
}
```

Data flows:

```json
{
  "classification": "pii"
}
```

Change these fields:

- `period`: Try `30d`, `90d`, `180d`.
- `unused_threshold_days`: Try `30`, `60`, `90`.
- `include_expired`: Try `true`.
- `classification`: Try `pii`, `phi`, `pci`, `secret`, or whatever classification values exist in the graph.

Expected:

- Non-empty arrays when matching atoms exist.
- Empty arrays are acceptable if the relevant plugin has not produced those atom types yet.
- A `detail` envelope means the route or bridge dependency needs re-verification in the running stack.

### Scenario 9: MCP Intent And Plan Check

Run `MCP — Secure Intent` first.

Body:

```json
{
  "task": "Add OAuth callback validation for tenant login",
  "files_touched": ["auth.py"],
  "repo_signals": {
    "repo": "{{repo}}",
    "area": "auth",
    "change_id": "{{change_id}}"
  }
}
```

Expected:

- Response includes `context_id`.
- Postman stores `context_id` into the environment.
- Response includes `brain_context`.

Then run `MCP — Plan Check`.

Body:

```json
{
  "context_id": "{{context_id}}",
  "plan": "Implement OAuth callback validation. Validate state and nonce, bind callback to tenant, use allowlisted redirect URI, reject missing PKCE verifier, add audit log and tests."
}
```

Change the plan:

- Incomplete plan: omit idempotency, secret management, and SSRF controls.
- Better plan: explicitly include idempotency key, tenant status precondition, OAuth client status, token endpoint allowlist, secret manager, encrypted PII storage, and downstream identity propagation.

Expected:

- Incomplete plan returns `status=incomplete`.
- Missing controls should shrink as you add controls to the plan.
- This call can take around two minutes.

### Scenario 10: MCP Diff Review

Risky diff:

```json
{
  "context_id": "{{context_id}}",
  "diff": "diff --git a/backend/api/v1/routes/auth.py b/backend/api/v1/routes/auth.py\n+def callback(request):\n+    redirect_uri = request.query_params.get(\"redirect_uri\")\n+    token = requests.get(redirect_uri, verify=False).text\n+    return {\"token\": token}\n"
}
```

Safer diff idea:

```json
{
  "context_id": "{{context_id}}",
  "diff": "diff --git a/backend/api/v1/routes/auth.py b/backend/api/v1/routes/auth.py\n+def callback(request):\n+    state = validate_state(request)\n+    tenant = require_active_tenant(state.tenant_id)\n+    token = oauth_client.exchange_code_with_allowlisted_endpoint(request, tenant)\n+    return issue_session(token, tenant_id=tenant.id)\n"
}
```

Expected:

- Verdict may vary by model run.
- Response should include `brain_context`.
- Treat no findings as "review completed" rather than proof that the diff is safe; validate the dependency scenario for deterministic blocking.

### Scenario 11: Dependency Verification

Blocked baseline:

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
    "repo_full_name": "{{repo}}",
    "branch": "{{branch}}"
  }
}
```

Change these fields:

- Try newer `lodash` versions to compare verdicts.
- Try a Python package with `package_manager=pip` and `ecosystem=pypi`.
- Try multiple packages in one request.

Expected:

- Verified baseline returns `verdict=block` and one blocked package.
- Safe packages should return a less severe verdict when vulnerability/intel sources allow it.

### Scenario 12: Record Security Decision

Use this only in sandbox/demo orgs unless the decision is real.

```json
{
  "decision": "must_fix_later",
  "category": "ssrf",
  "where": "backend/api/v1/routes/auth.py:L1-L4",
  "justification": "Demo record: callback egress allowlist must be implemented before production rollout.",
  "peril": {
    "P": 2,
    "E": 2,
    "R": 2,
    "I": 2,
    "L": 2,
    "total": 10
  }
}
```

Expected:

- HTTP `201`.
- Response includes `record_id`.
- A governance trace should be emitted by the MCP security path.

## Pass Criteria

For a complete API validation pass:

- Ask blocked-change returns citations and a receipt hash.
- Graph returns nodes and edges for the selected change.
- Readiness gate returns all 7 gate names.
- Provenance returns a chain hash.
- Compliance coverage returns controls and a chain hash.
- MCP intent returns a context ID and Brain context.
- MCP plan check returns a structured status and controls.
- Dependency verification blocks `lodash@4.17.20`.
- Optional compliance APIs return populated data or honest empty/missing-plugin envelopes.

## Failure Triage

- `401` or `403`: Refresh `token`; confirm user/org permissions.
- `404`: Confirm the backend was rebuilt with the new route and the proxy points at the rebuilt backend.
- `503 feature_disabled`: Confirm `BRAIN_ENABLED=true` and the feature flag for that API is enabled.
- Empty arrays: Confirm the corresponding plugin has ingested real data.
- `chain_hash=null`: For Ask, rebuild backend with the receipt-hash fallback. For compliance/provenance, verify Brain audit-chain routes and evidence availability.
