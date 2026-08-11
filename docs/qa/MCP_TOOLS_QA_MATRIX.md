# CognitivTrust MCP Tools — QA Matrix

**Purpose:** Track automated/agent-side validation of the **five MCP tools** exposed by the CognitivTrust MCP integration (Cursor / Claude Code / compatible clients).

**References:** [`docs/features/mcp-security/overview.md`](../features/mcp-security/overview.md), backend routes under `backend/api/v1/routes/mcp_security.py`, gateway [`mcp-gateway/src/`](../../mcp-gateway/src/).

---

## Tool inventory

| Tool | Role in workflow | Required inputs |
|------|-------------------|-----------------|
| `secure_intent` | **Before planning** — threat brief + `context_id` | `task` (required); optional `files_touched`, `repo_signals` |
| `secure_plan_check` | **After plan, before code** — gaps vs controls | `plan` (required); `context_id` from `secure_intent` |
| `secure_diff_review` | **Before showing user a diff** — block/warn/ok | `diff` (required); `context_id` |
| `verify_dependencies` | **Before any package install** — SCA gate | `source`, `package_manager`, `packages`; `install_command` required when `source=mcp` |
| `record_security_decision` | **Disposition** accepted risk / FP / fix later | `decision`, `category`, `where`, `justification`, `peril` |

---

## Automated smoke results (2026-05-05)

Executed from the Cursor MCP integration (`user-cognitivtrust` server). Results below are **point-in-time**; re-run after gateway or backend upgrades.

### `secure_intent`

| Case | Input summary | Result |
|------|----------------|--------|
| SI-1 | Task: add QA markdown docs; files `DASHBOARD_QA_TEST_CASES.md`, `MCP_TOOLS_QA_MATRIX.md`; repo FastAPI+React | **OK** — returned `context_id` + brief_text listing threat surface, required controls (AUTH\*, AUTHZ\*, INP\*, etc.), `expires_at`. |

### `secure_plan_check`

| Case | Input summary | Result |
|------|----------------|--------|
| SPC-1 | Plan: add docs under `docs/qa/`, commit on `test-1`, no secrets; linked `context_id` from SI-1 | **status: `incomplete`** — `missing_controls`: authn_dependency, per_object_authz, server_side_calculation, state_precondition, input_bounds; suggested_pattern_text returned (expected for doc-only workflow — **not** a product defect). |

**Interpretation:** Plan-check correctly pushes explicit secure coding patterns. For **documentation-only** changes, either attach a plan that explicitly maps each control to “N/A — docs only” or accept `incomplete` as informational.

### `secure_diff_review`

| Case | Input summary | Result |
|------|----------------|--------|
| SDR-1 | Minimal unified diff adding `docs/qa/NEW.md`; same `context_id` | **verdict: `ok`** — no findings. |

### `verify_dependencies`

| Case | Input summary | Result |
|------|----------------|--------|
| VD-1 | `pip install requests==2.32.5`, package `requests`, context `CognitivTrust/platform`, branch `test-1` | **verdict: `allow`** — summary “Allowed all requested packages”; metadata lists `pypi_registry`, `osv`, `engine_version: sca-v1`. |
| VD-err | Earlier call missing `install_command` with `source=mcp` | **Error** (schema) — confirms validation works. |

### `record_security_decision`

| Case | Input summary | Result |
|------|----------------|--------|
| RSD-1 | Intentionally **not** invoked during smoke | N/A — avoids persisting test dispositions to production governance stores during QA. |

---

## Live MCP results (2026-05-05) — multi-scenario pass

Executed via **`call_mcp_tool`** on server **`user-cognitivtrust`** (same path as a customer IDE integration). Evidence is **runtime responses**, not documentation.

### `secure_intent`

| Case | Input summary | Result |
|------|----------------|--------|
| SI-2 | OAuth callback + session task; `files_touched` `auth_callback.py`, `session_store.py`; `repo_signals` FastAPI / OAuth2 / PostgreSQL | **OK** — `context_id` returned (used as `1cac3fb0-d44b-497f-ba4e-9c20022728ca` for linked calls); rich brief (SSRF, state transition, ownership, E.8 refs). |
| SI-3 | Minimal task: “Fix typo in README.” | **OK** — shorter brief; new `context_id` `78bf6e9c-4568-47d2-a4a9-9fa1d73e7d61`. |
| SI-M1 | ~8 KB UTF-8 boundary | **Not executed live** — schema documents max 8 KB for `task`; oversized payloads should be validated in staging with a scripted client to avoid IDE transport limits. |

### `secure_plan_check`

| Case | Input summary | Result |
|------|----------------|--------|
| SPC-2 | Docs-only plan + `context_id` from SI-2 | **status: `incomplete`** — large `missing_controls` list + `suggested_pattern_text` (expected vs OAuth-classification brief). |
| SPC-3 | Detailed OAuth implementation plan mapping controls (vault, state/csrf, idempotency, SSRF allowlist, rate limit, logging) + same `context_id` | **status: `incomplete`** — residual gaps listed: `inter_service_authn`, `input_bounds`, `state_transition_check`, `pii_field_encryption`, `cors_strict`, `ownership_filter` — shows tool continues to demand explicit coverage until satisfied. |
| SPC-err | Invalid `context_id` string (not a UUID) | **Rejected at MCP layer** — JSON-schema / regex validation error (`invalid_format` on `context_id`); plan-only calls remain valid without `context_id`. |

### `secure_diff_review`

| Case | Input summary | Result |
|------|----------------|--------|
| SDR-2 | Benign README unified diff + `context_id` from SI-2 | **verdict: `ok`** — empty findings. |
| SDR-3 | Adversarial diff: `exec(request.args.get("code"))` + env password line | **verdict: `block`** — findings: `secrets_in_code` (app.py:L2), `prompt_injection` (app.py:L3); `suggested_revision` lists secret externalization + prompt isolation. |

### `verify_dependencies`

| Case | Input summary | Result |
|------|----------------|--------|
| VD-2 | `pip install requests==2.32.3`, `source=mcp`, project CognitivTrust/platform / test-1 | **verdict: `block`** — OSV GHSA-9hjg-9r4m-mvj7; `safer_versions` recommends `==2.32.4`. |
| VD-3 | `pip install django==1.11.29` | **verdict: `block`** — multiple critical/high advisories; `safer_versions` suggests e.g. `==3.2.15`. |
| VD-4 | `npm install lodash@4.17.21` | **verdict: `block`** — GHSA-r5fr-rjxr-66jc; `safer_versions` → `4.18.0`. |
| VD-5 | `pip install requests==2.32.5` | **verdict: `allow`** — PyPI + OSV metadata, `engine_version: sca-v1`. |
| VD-6 | `npm install lodash@4.18.0` | **verdict: `allow`**. |
| VD-err | `source=mcp`, `install_command: null` | **Validation error** — `install_command is required for source='mcp'`. |

### `record_security_decision`

| Case | Input summary | Result |
|------|----------------|--------|
| RSD-2 | — | **Skipped** — no confirmed non-production governance tenant in this run; avoids polluting production disposition stores. Re-run in **staging** with real PERIL + Governance UI verification (see **M5**). |

---

## Manual follow-ups (customer / staging)

| ID | Tool | Scenario |
|----|------|----------|
| M1 | `secure_intent` | Task near 8 KB UTF-8 boundary — expect bounded behavior or clear error. |
| M2 | `secure_plan_check` | Plan containing malicious instruction override — expect `status` reflects missing controls / revision guidance. |
| M3 | `secure_diff_review` | Diff introducing `eval(` or secret — expect **block** or **warn** with `suggested_revision`. |
| M4 | `verify_dependencies` | Known-vulnerable package version — expect **block** or **warn** with `safer_versions`. |
| M5 | `record_security_decision` | Valid PERIL vector — persists decision; verify UI reflects disposition in Governance traces. |

---

## Enterprise readiness checklist (MCP)

- [ ] MCP gateway **fail-closed** for governance hooks in prod (`CT_FAIL_OPEN` not default true).
- [ ] Tool calls authenticated and **org-scoped**; no cross-tenant `context_id` reuse.
- [ ] Rate limits per org on MCP-backed APIs.
- [ ] Audit log entries when `record_security_decision` persists customer accept/suppress actions.
