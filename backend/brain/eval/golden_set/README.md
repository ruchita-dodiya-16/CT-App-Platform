# Golden Set (24 tasks)

Per V1 plan §10 + verify-and-readiness addendum:

| Bucket            | Count | Folder              |
| ----------------- | ----- | ------------------- |
| PR context        | 5     | `pr_context/`       |
| Threat classify   | 5     | `threat_classify/`  |
| Ownership         | 5     | `ownership/`        |
| Hallucination     | 5     | `hallucination/`    |
| Change spine      | 3     | `change_spine/`     |
| Verify            | 3     | `verify/`           |
| Readiness         | 1     | `readiness/`        |

Each task is one JSON file with this minimal schema:

```json
{
  "id": "pr_context_001",
  "bucket": "pr_context",
  "strategy": "pr_review",
  "input": { "...request body for the assembler/api..." },
  "expectations": {
    "must_cite_atom_ids": ["..."],
    "must_not_cite_atom_ids": ["..."],
    "min_precision_at_10": 0.9,
    "max_hallucination_rate": 0.005
  },
  "tags": ["change-spine", "decision-recall"]
}
```

The runners read every JSON under this folder, dispatch to the right strategy
endpoint, and emit metrics to Prometheus + a JSON report under
`brain/eval/reports/`.
