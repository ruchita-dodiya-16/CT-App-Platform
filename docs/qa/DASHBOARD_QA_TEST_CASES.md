# Executive Dashboard — Manual QA Test Cases

**Product:** CognitivTrust Platform
**Area:** `/dashboard` (Executive Dashboard)
**Source:** [`frontend/src/pages/DashboardPage.jsx`](../../frontend/src/pages/DashboardPage.jsx), [`frontend/src/services/api.js`](../../frontend/src/services/api.js) (`dashboardAPI.getExecutiveMetrics`)

Use these cases when validating each release as a **new org member** or **customer admin**. Record **Pass / Fail / Blocked** and screenshots for failures.

---

## Preconditions

| ID | Precondition |
|----|----------------|
| P1 | User is authenticated (`ct_auth` present or session valid). |
| P2 | User belongs to an organization (`requireOrg` satisfied). |
| P3 | Org has at least one connected project or historical run data (some widgets empty without data — note expected vs bug). |
| P4 | Network can reach `VITE_API_BASE_URL` (see `/app/env.js` in deployed env). |

---

## Suite A — Load & shell

| ID | Step | Expected |
|----|------|----------|
| A1 | Navigate to `/dashboard` | Page title area shows **Executive Dashboard** and subtitle about decision-first posture. |
| A2 | Hard refresh (Ctrl/Cmd+Shift+R) | Skeleton loaders appear briefly; no infinite spinner. |
| A3 | Open DevTools → Network; filter `executive-metrics` | GET succeeds (200); response JSON matches widgets (not HTML error page). |
| A4 | Toggle period **7 / 14 / 30 days** | Dropdown updates; new request issued with `period_days`; charts/cards refresh. |

---

## Suite B — Tier 1: Immediate Attention

Components: `RiskScoreCard`, `ReleaseGateCard`, `AttentionQueue`.

| ID | Step | Expected |
|----|------|----------|
| B1 | Verify **Risk score** card renders numeric/text summary | No blank card unless API explicitly returns empty; loading skeleton while fetching. |
| B2 | Verify **Release gate** card shows status copy | Aligns with API `release_gate` payload. |
| B3 | Verify **Attention queue** lists items or empty state | Empty state copy is understandable (not raw JSON). |
| B4 | Resize viewport mobile / desktop | Three-column tier collapses to single column without horizontal overflow. |

---

## Suite C — Tier 2: Trends & trade-offs

Components: `TimeToReleaseCard` (horizontal), `SeverityTrendChart`, `FindingChurnChart`.

| ID | Step | Expected |
|----|------|----------|
| C1 | **Time to release** strip visible | Data or sensible empty state. |
| C2 | **Severity trend** chart | Renders for selected `periodDays`; axes readable. |
| C3 | **Finding churn** chart | Renders; legend/tooltips work on hover if implemented. |
| C4 | Change period from 7 → 30 days | Both charts request/consume data consistent with period (no stale labels). |

---

## Suite D — Tier 3: Diagnostics

Components: `RunHealthStrip`, `TopRiskyProjects`.

| ID | Step | Expected |
|----|------|----------|
| D1 | **Run health** strip | Shows run/status summary or empty state. |
| D2 | **Top risky projects** | Lists projects or empty state; links to project detail if applicable (verify click targets). |

---

## Suite E — Polling & resilience

Implementation: 30s auto-refresh, max 3 consecutive silent failures then polling stops (`MAX_POLL_ERRORS`).

| ID | Step | Expected |
|----|------|----------|
| E1 | Stay on dashboard ≥ 35s | At least one background refetch occurs without full page reload. |
| E2 | Simulate API failure (DevTools → Offline / block URL) | User-visible error path or streak behavior; tab does not freeze; polling backs off after repeated failures per code. |
| E3 | Restore network | Manual refresh or successful refetch restores data. |

---

## Suite F — Security & enterprise checks

| ID | Step | Expected |
|----|------|----------|
| F1 | Call executive-metrics API **without** `Authorization` | `403` / `401` from API (verify in Network tab). |
| F2 | Same user, two browser profiles | Same org sees consistent metrics; **different org** must not see other org’s data (requires second account — IDOR spot-check). |
| F3 | Confirm no secrets in Network responses | JWT not echoed in JSON bodies for dashboard endpoint. |

---

## Suite G — Accessibility & UX (baseline)

| ID | Step | Expected |
|----|------|----------|
| G1 | Tab through period `<select>` | Focus visible; keyboard changes value. |
| G2 | Run axe or Lighthouse (Accessibility) | No critical violations on dashboard route (document score). |

---

## Sign-off template

| Tester | Date | Build / commit | Environment | Result |
|--------|------|----------------|-------------|--------|
| | | | | Pass / Fail |

**Failures:** (link issues, attach screenshots)
