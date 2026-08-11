# Manual QA run sheet — Executive Dashboard & APIs

**Purpose:** Paste results from **live** validation (browser + Network tab + optional `curl`) while authenticated to your staging/production tenant. Paired with [`DASHBOARD_QA_TEST_CASES.md`](./DASHBOARD_QA_TEST_CASES.md).

| Field | Value |
|-------|--------|
| Tester | |
| Date | |
| Commit / build | |
| Environment URL | |
| API base (`VITE_API_BASE_URL` or equivalent) | |

## API spot-checks (repeat per `period_days`)

| ID | Request | Expected | Pass / Fail / Blocked | Notes |
|----|---------|----------|------------------------|-------|
| API-7 | `GET /v1/dashboard/executive-metrics?period_days=7` with `Authorization` | `200`, JSON with tier keys | | |
| API-14 | Same with `period_days=14` | `200`, consistent shape | | |
| API-30 | Same with `period_days=30` | `200`, consistent shape | | |
| API-401 | Same endpoint **without** `Authorization` | `401` or `403` | | |

Backend route reference: `GET /v1/dashboard/executive-metrics` ([`backend/api/v1/routes/dashboard.py`](../../backend/api/v1/routes/dashboard.py)).

## Suites A–G (from DASHBOARD_QA_TEST_CASES)

Use **Pass / Fail / Blocked** per step; attach screenshots for failures.

| Suite | IDs | Result summary |
|-------|-----|----------------|
| A — Load & shell | A1–A4 | |
| B — Tier 1 | B1–B4 | |
| C — Tier 2 | C1–C4 | |
| D — Tier 3 | D1–D2 | |
| E — Polling | E1–E3 | |
| F — Security | F1–F3 | |
| G — A11y baseline | G1–G2 | |

## Sign-off

| Role | Name | Date |
|------|------|------|
| Tester | | |
| Reviewer (optional) | | |
