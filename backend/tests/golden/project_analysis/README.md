# Project Analysis Golden Outputs

This directory holds reference outputs from the project analysis pipeline used
for parity / regression testing.

## Structure

```
golden/project_analysis/
  <repo-slug>/
    architecture.mmd                         — saved architecture Mermaid diagram
    threat_model.json                        — pre-verification findings
    validated_deduplicated_threat_model.json — post-verification findings
    fingerprint.json                         — structural fingerprint (counts, categories)
    metrics.json                             — wall time, token usage per stage
```

## How to Capture

Run `scripts/capture_golden.py` against a live deployment with a project that
has connected repos. The script runs the full pipeline and saves outputs here.

```bash
cd backend
python scripts/capture_golden.py --project-id <id> --slug <repo-slug>
```

## How Golden Tests Work

`backend/tests/test_golden_project_analysis.py` loads `fingerprint.json` and
asserts the current pipeline output stays within tolerance:

- Architecture node count: within ±30% of golden
- Finding count: within ±50% of golden (intentionally loose; LLM output varies)
- Finding categories: same set of categories present
- Severity distribution: same dominant severity bucket

## Repos Used as Baselines

Add entries here as golden captures are taken:

| Slug | Repo | Captured | Total Files | Findings |
|------|------|----------|-------------|----------|
| (add after first capture) | | | | |
