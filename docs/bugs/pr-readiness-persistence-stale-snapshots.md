---
title: "Bug: PR readiness stuck on stale blocked snapshots"
tags: [bugs, prs, linker, pr-analysis, persistence]
---

# PR readiness stuck on stale blocked snapshots

**Fixed in**: `0e405b4` (2026-05-25)  
**Components**: `change_edge_linker.py`, `pr_analysis_tasks.py`, `project_analysis_extractor`

---

## Symptom

- PR readiness score remained **blocked** after analysis completed successfully.
- Recompute appeared to run but Postgres/Neo4j still served an old snapshot.
- Project rollup understated readiness for active PRs.

---

## Root cause

The change edge linker could **persist a stale blocked row** when a fresh recompute was available but blocked by debounce or partial emit paths. PR-scoped analysis did not always emit Brain facts, so upstream evidence for readiness was missing or outdated. Service criticality from analysis was not always preserved in the graph path.

---

## Fix

- Linker persistence saves **fresh** snapshots instead of falling back to stale blocked rows.
- `pr_analysis_tasks` emits Brain facts for PR-scoped analysis runs.
- Explicit service criticality preserved in extractor output.
- Regression: `test_change_edge_linker_readiness.py`, `test_pr_analysis_tasks_gaps.py`.

---

## Troubleshooting

1. Confirm PR analysis task completed (Celery / backend logs).
2. Check Neo4j for recent atoms on the change node.
3. Trigger recompute:

```bash
curl -X POST -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v2/changes/{change_id}/readiness/recompute?org_id=1"
```

4. Verify `readiness_timeseries` latest row `computed_at` in postgres-brain.

---

## Prevention

- Enable `BRAIN_PR_ANALYSIS` (brain bridge flag) where PR scoring is required.
- Run baseline analysis before expecting meaningful PR deltas ([baseline safety net](README.md#changelog-summary) in meta orchestrator).

---

## Related

- [readiness-presentation-stale-scores](readiness-presentation-stale-scores.md)
- [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md)
