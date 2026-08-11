---
title: "Bug: Why this score showed stale or broken readiness"
tags: [bugs, prs, readiness, presentation, neo4j]
---

# Why this score showed stale or broken readiness

**Fixed in**: `215c3d5` (2026-05-24)  
**Components**: `prs_v1_shim.py`, `change_edge_linker.py`, `readiness_scorer.py`

---

## Symptom

- “Why this score” drawer empty, wrong components, or inconsistent with the headline score.
- Readiness band did not reflect recent graph updates.
- Intermittent errors when loading explain payload.

---

## Root cause

Three interacting issues:

1. **Presentation shim** depended on a stale `reason.component` field that no longer matched the v2 breakdown.
2. **Linker cache** stored a partial payload; cache reads were not hardened when Redis returned incomplete JSON.
3. **Scorer freshness** compared Neo4j `datetime` values without consistent coercion, so age calculations were wrong.

---

## Fix

- Removed stale `reason.component` dependency; explain path uses current v2 fact keys.
- Full readiness payload stored in linker cache; safer cache read fallbacks.
- Neo4j datetime normalization in scorer (+ regression test `test_readiness_scorer_pure.py`).

---

## Troubleshooting

```bash
# Force recompute
curl -X POST -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v2/changes/{change_id}/readiness/recompute?org_id=1"

# Compare readiness vs explain
curl -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v2/changes/{change_id}/readiness?org_id=1" | jq .computed_at
curl -H "Authorization: Bearer $JWT" \
  "http://localhost:18080/v2/changes/{change_id}/readiness/explain?org_id=1" | jq .
```

Clear org-scoped cache only if you understand TTL impact (`BRAIN_READINESS_CACHE_TTL_S`, default 600s).

---

## Prevention

- After linker/scorer deploys, spot-check explain for a change with recent atoms.
- Monitor `brain_prs_explainer_fallback_total` if LLM explain is enabled.

---

## Related

- [pr-readiness-persistence-stale-snapshots](pr-readiness-persistence-stale-snapshots.md)
- [Production Readiness Score (PRS)](../features/governance/production-readiness-score.md)
