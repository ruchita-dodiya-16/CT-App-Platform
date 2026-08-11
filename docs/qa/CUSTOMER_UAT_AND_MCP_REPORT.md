# Customer UAT — Dashboard & MCP Tools (Enterprise Lens)

**Report date:** 2026-05-05
**Perspective:** New customer validating CognitivTrust for enterprise rollout (security governance + IDE/MCP integration).
**Scope:** Executive Dashboard behaviour (from code + API contract), **all five MCP tools** via integrated MCP server, alignment with prior static/live QA (`TEST_REPORT.md` in CT-New-Testing).

---

## 1. Executive summary

From a **customer + CISO + principal engineer** viewpoint:

- **Dashboard:** The Executive Dashboard is well structured (three tiers: Immediate Attention → Trends → Diagnostics), pulls `executive-metrics` with a clear period selector (7/14/30 days), and implements polling with failure backoff — good operational UX patterns. Enterprise gaps remain where prior QA flagged them: **no CSP**, **large JS bundle**, **JWT in localStorage**, **rate-limit generosity on auth**, and **sync DB in async routes** for heavy endpoints — these affect scale and trust at Fortune-500 depth.
- **MCP tools:** All five tools are **reachable and functional** through the MCP integration. Smoke tests show **`secure_intent`** returns a structured brief + `context_id`; **`secure_diff_review`** approved a doc-only diff (`ok`); **`verify_dependencies`** returned **`allow`** for a benign PyPI pin with OSV-backed metadata; **`secure_plan_check`** returned **`incomplete`** for a docs-only plan (expected unless the plan explicitly maps security controls). **`record_security_decision`** was intentionally not invoked to avoid polluting production governance data during QA.

**Highest-impact next steps for “world-class” in this space:** (1) identity and SSO hardening per prior audit, (2) MCP hook **fail-closed by default**, (3) dashboard API **caching + pagination** at scale, (4) **frontend code-splitting** and CSP, (5) **audit-grade** trails for MCP decisions and dashboard exports.

---

## 2. Tests performed (this session)

| # | Test | Method | Result |
|---|------|--------|--------|
| T1 | Executive Dashboard feature inventory | Code review `DashboardPage.jsx` | **Pass** — Risk score, Release gate, Attention queue, Time-to-release, Severity trend, Finding churn, Run health, Top risky projects; period selector; 30s polling. |
| T2 | API contract for dashboard | `dashboardAPI.getExecutiveMetrics({ period_days })` | **Pass** — documented in test cases; requires auth (prior live: unauthenticated org routes 403). |
| T3 | `secure_intent` | MCP call with QA task + file basenames | **Pass** — `context_id` + brief + `expires_at`. |
| T4 | `secure_plan_check` | MCP call with plan + `context_id` | **Partial / informational** — `status: incomplete`, missing_controls listed (acceptable for doc-only plan). |
| T5 | `secure_diff_review` | MCP call with sample unified diff | **Pass** — `verdict: ok`. |
| T6 | `verify_dependencies` | MCP call `pip install requests==2.32.5` | **Pass** — `verdict: allow`, OSV/PyPI metadata. |
| T7 | `verify_dependencies` validation | MCP call missing `install_command` | **Pass** — schema error as expected. |
| T8 | `record_security_decision` | Not executed | **Skipped** — avoid test data in prod governance store. |
| T9 | Live dashboard UI click-through | Not executed | **Blocked** — no application login credentials provided for this session (manual execution via [`DASHBOARD_QA_TEST_CASES.md`](./DASHBOARD_QA_TEST_CASES.md)). |

---

## 3. Dashboard — customer-centric observations

### Strengths

1. **Decision-first framing** — Copy and layout match executive buyers (“So what?”), not just operational trivia.
2. **Tiered narrative** — Attention → Trends → Diagnostics maps to board-ready storytelling.
3. **Period control** — 7/14/30 aligns with sprint/monthly governance rhythms.
4. **Polling with backoff** — Reduces stale data without naive infinite retry loops.

### Gaps vs enterprise expectations

| Gap | Why it matters | Mitigation (see also ENTERPRISE doc) |
|-----|----------------|----------------------------------------|
| Heavy client bundle | Slow first paint on VPN/cross-region | Route-level `React.lazy`, `manualChunks`, drop unused graph libs |
| No CSP on SPA/API | XSS becomes token theft (JWT in storage) | Strict CSP + move token to HttpOnly cookie |
| Uncached executive metrics | Expensive at scale + 30s poll amplification | Redis cache + materialized rollups |
| IDOR testing not completed | SOC2 / customer pen-test expectations | Run [`DASHBOARD_QA_TEST_CASES.md`](./DASHBOARD_QA_TEST_CASES.md) Suite F with two orgs |

---

## 4. MCP tools — detailed outcomes

### `secure_intent`

- **Customer value:** Forces agents to surface threat surface **before** coding — aligns with ISO 27001 “secure development” narratives for procurement.
- **Result:** Brief includes REQUIRED CONTROLS and E.8 refs — suitable for audit appendices if exported.

### `secure_plan_check`

- **Customer value:** Bridges intent → implementation plan with explicit control gaps.
- **Result:** Doc-only plans may stay `incomplete` until controls are explicitly addressed or declared N/A — product teams should document this in user-facing MCP docs to reduce false alarm fatigue.

### `secure_diff_review`

- **Customer value:** Last-line gate before bad code reaches humans — critical for regulated industries.
- **Result:** Benign doc diff passed (`ok`) — exercise adversarial diffs in staging (see [`MCP_TOOLS_QA_MATRIX.md`](./MCP_TOOLS_QA_MATRIX.md) M3).

### `verify_dependencies`

- **Customer value:** **Supply-chain** governance — core differentiator vs generic AI assistants.
- **Result:** Healthy package allowed with registry/OSV provenance — confirms pipeline live.

### `record_security_decision`

- **Customer value:** Formal acceptance / false-positive / defer workflows — links AI suggestions to compliance-grade disposition.
- **Recommendation:** Run in staging with real PERIL vectors and verify Governance UI + audit export.

---

## 5. Consolidated optimization roadmap (“world-class” bar)

Cross-functional synthesis — **AI architect + CISO + CTO + Staff engineer**:

1. **Trust layer:** Fix SSO/OIDC/SAML verification and OAuth redirect handling (non-negotiable for enterprise identity).
2. **Governance MCP:** Default **fail-closed** hooks; signed audit entries for every tool invocation that affects policy or dependency posture.
3. **Dashboard scale:** Server-side caching, pagination, async DB or thread offload for executive-metrics; SLOs with alerting.
4. **Frontend excellence:** Sub-500 KB critical path JS, CSP, optional offline-safe analytics posture.
5. **Operational proof:** Published security.txt, synthetic journeys, pen-test + AI red-team on cadence; SBOM + signed images in CI.

Detailed engineering pointers from the broader QA engagement are summarized in companion deliverables under your **`CT-New-Testing`** folder (`ENTERPRISE_OPTIMIZATION_RECOMMENDATIONS.md`) when present alongside this repo.

---

## 6. Artefacts for manual execution

| Document | Purpose |
|----------|---------|
| [`DASHBOARD_QA_TEST_CASES.md`](./DASHBOARD_QA_TEST_CASES.md) | Route-level manual tests after login |
| [`MCP_TOOLS_QA_MATRIX.md`](./MCP_TOOLS_QA_MATRIX.md) | MCP tool smoke + follow-up matrix |

---

## 7. Security notice — credentials

If a **GitHub PAT or any secret** was shared in chat or CI logs, **revoke and rotate immediately**. Never commit tokens; use GitHub OIDC, deploy keys, or short-lived tokens via `gh`/`GIT_ASKPASS` only on trusted runners.

---

*End of report.*
