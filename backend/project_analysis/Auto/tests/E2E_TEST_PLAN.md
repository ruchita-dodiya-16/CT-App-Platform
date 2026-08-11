# Project Analysis + AutoFix E2E Test Plan

## Overview

This test plan covers the full production flow from Project Analysis output through AutoFix with explicit Apply AutoFix gating. All tests use offline fakes — no real GitHub, Slack, LLM, or network access.

## Flow Diagrams

### Pipeline Analysis Hook (auto_merge=False)
```
PA Pipeline
  → validated_deduplicated_threat_model.json
  → AutoFixEngine(auto_merge=False)
     → VFS-first source read
     → classify / codemod / LLM-path
     → strict validation
     → tier assignment
     → Tier 1: advisory only (auto_merge_blockers: auto_merge_disabled)
     → Tier 2: opens review PR (no auto-merge)
     → Tier 3: developer_prompt with 'use MCP'
```

### Apply AutoFix Action (auto_merge=True)
```
UI: POST /projects/{id}/autofix/run
  → Redis lock (409 if running)
  → Celery: run_autofix_standalone(auto_merge=True)
     → VFS context setup
     → AutoFixEngine(auto_merge=True)
        → Tier 1: merge when CI/policy allow
        → Tier 2: opens review PR (merge only after approved_tier2_finding_ids)
        → Tier 3: developer_prompt with 'use MCP'
  → Slack notify: AutoFixRunMessage
     → Tier 1 merged: Revert button
     → Tier 2: PR link, pending count
     → Tier 3: developer prompt summary
```

### Tier-2 Merge Approval
```
Human reviews Tier-2 PR
  → Celery: apply_tier2_autofix(approved_tier2_finding_ids={id})
     → AutoFixEngine(approved_tier2_finding_ids={id}, auto_merge=True)
        → _auto_apply_tier2_if_approved() → squash merge
```

## Scope Matrix

| Area | Test File | Markers | Fake Dependencies |
|------|-----------|---------|-------------------|
| 1. PA output contract | test_e2e_project_analysis_to_autofix.py | e2e, no_network | PA JSON fixtures |
| 2. Apply AutoFix gate | test_e2e_project_analysis_to_autofix.py | e2e, no_network | FakeGitHubClient |
| 3. VFS-first source | test_autofix_vfs_e2e.py | e2e, no_network | FakeVFSContext |
| 4. Deterministic path | test_autofix_tiers_e2e.py | e2e, no_network | vulnerable_repos/ |
| 5. LLM path | test_autofix_tiers_e2e.py | e2e, no_network | FakeLLMGateway |
| 6. Simulation/validation | test_autofix_tiers_e2e.py | e2e, no_network | monkeypatch |
| 7. Tier behavior | test_autofix_tiers_e2e.py | e2e, no_network | all fakes |
| 8. PR/VCS behavior | test_autofix_revert_e2e.py | e2e, no_network | FakeGitHubClient |
| 9. Revert flow | test_autofix_revert_e2e.py | e2e, no_network | FakeGitHubClient |
| 10. Slack/notification | test_autofix_slack_e2e.py | e2e, no_network | CapturingChatPlugin |
| 11. Idempotency/concurrency | test_autofix_revert_e2e.py | e2e, no_network | FakeGitHubClient |
| 12. Multi-repo/path edge cases | test_autofix_vfs_e2e.py | e2e, no_network | FakeVFSContext |
| 13. Failure cases | test_e2e_project_analysis_to_autofix.py | e2e, no_network | PA JSON fixtures |
| 14. Scale/performance | test_autofix_vfs_e2e.py, test_autofix_tiers_e2e.py | e2e, slow | FakeVFSContext |
| 15. Security/safety | test_autofix_tiers_e2e.py | e2e, security | monkeypatch |

## Fixture Catalog

### Project Analysis Fixtures (`fixtures/project_analysis/`)

| File | Purpose |
|------|---------|
| `valid_validated_threat_model.json` | 2 verified findings, canonical schema |
| `valid_threat_model.json` | 3 raw findings (pre-verification) |
| `architecture.mmd` | Minimal valid Mermaid diagram |

Variants generated in tests by `create_project_analysis_fixture()`:
- `valid` – well-formed, verified findings
- `empty` – validated file has 0 findings
- `invalid_json` – validated file is malformed JSON
- `fallback_used` – metadata.fallback_used = True
- `unverified_only` – validated file absent

### Vulnerable Mini-Repos (`fixtures/vulnerable_repos/`)

| Subdir | Language | Pattern | Finding file |
|--------|----------|---------|--------------|
| `hardcoded_secret/` | Python | API_KEY hardcoded | finding.json |
| `cors_wildcard/` | Python | allow_origins=['*'] | finding.json |
| `missing_auth/` | JavaScript | Unprotected admin route | finding.json |
| `sql_pattern/` | Python | f-string SQL injection | finding.json |
| `weak_crypto/` | Python | MD5 password hash | finding.json |

### Fake Services

| Service | Class | Location |
|---------|-------|---------|
| VFS content | `FakeVFSContext` | e2e_fakes/fake_vfs.py |
| GitHub client | `FakeGitHubClient` | e2e_fakes/fake_github.py |
| Chat/Slack | `CapturingChatPlugin` | e2e_fakes/fake_slack.py |
| LLM gateway | `make_fake_llm_gateway()` | e2e_fakes/fake_llm.py |
| CI status | `FakeCIProvider` | e2e_fakes/fake_ci.py |

## Assertion Checklist

Required metadata keys per result tier:

| Key | Tier 1 (apply) | Tier 2 | Tier 3 |
|-----|----------------|--------|--------|
| `patch` | non-empty diff | non-empty diff | None |
| `tier` | TIER_1 | TIER_2 | TIER_3 |
| `confidence` | ≥ policy threshold | any | any |
| `metadata.auto_merge_blockers` | empty when merged | N/A | N/A |
| `metadata.merge_sha` | set when auto-merged | absent | absent |
| `metadata.pr_number` | set when PR opened | set when PR opened | absent |
| `metadata.developer_prompt` | optional | optional | **required** |
| `developer_prompt contains 'use MCP'` | N/A | N/A | **required** |
| `metadata.source_origin` | vfs/materialized/local | vfs/materialized/local | unavailable (if no source) |
| `metadata.autofix_rollback` | set when merged | absent | absent |
| `metadata.manual_approval_required` | absent | True | absent |

## CI Runbook

### Local fast run (no Docker needed)

```bash
cd backend
python -m pytest project_analysis/Auto/tests/test_e2e_project_analysis_to_autofix.py \
                  project_analysis/Auto/tests/test_autofix_vfs_e2e.py \
                  project_analysis/Auto/tests/test_autofix_tiers_e2e.py \
                  project_analysis/Auto/tests/test_autofix_revert_e2e.py \
                  project_analysis/Auto/tests/test_autofix_slack_e2e.py \
  -m "e2e and not slow" -q --tb=short
```

### Full suite including slow scale tests

```bash
cd backend
python -m pytest project_analysis/Auto/tests/ -m "e2e" -q --tb=short
```

### Full AutoFix regression (all ~550 tests)

```bash
cd backend
python -m pytest project_analysis/Auto/tests/ project_analysis/Auto/ingest/tests/ -q --tb=short
```

### GitHub Actions (recommended addition)

Copy `project_analysis/Auto/tests/eval/autofix-eval.workflow.example.yml` to `.github/workflows/autofix-e2e.yml` and add:

```yaml
      - name: Run AutoFix E2E tests
        run: |
          cd backend
          python -m pytest project_analysis/Auto/tests/test_e2e_*.py \
                            project_analysis/Auto/tests/test_autofix_*_e2e.py \
            -m "e2e and not slow" -q --tb=short
        env:
          AUTOFIX_LLM_ENABLED: "0"
          AUTOFIX_EXPLOIT_REPLAY_ENABLED: "0"
          AUTOFIX_DRY_RUN: "0"
```

## Known Gaps and Future Tests

| Gap | Status | Recommended Action |
|-----|--------|-------------------|
| `verification_ruleset_version` field | Not implemented in codebase | Use `metadata.fallback_used` and quality gate as proxy |
| Real GitHub E2E | `test_staging_optional.py` skipped | Enable with staging GitHub App token + test org |
| Live LLM regression | No real provider calls | Opt-in nightly with `AUTOFIX_LLM_ENABLED=1` + real key |
| Real ZAP/TruffleHog probes | `NoopSandboxRunner` in CI | Enable with `AUTOFIX_EXPLOIT_REPLAY_ENABLED=1` + sandbox |
| Celery/API full-stack | Mocked task dispatch | Add FastAPI `TestClient` + in-process Celery for integration |
| Slack webhook delivery | Format tested only | Add recorded fixture or mock httpx for delivery assertion |
| Slack Tier-2 "Apply All" button | Payload ready, UI incomplete | Wire `TASK_APPLY_TIER2_AUTOFIX` to Slack handler when implemented |
| AutoFix not in pre-push CI | `testpaths = tests` only | Add E2E job to `.github/workflows/` or extend pre-push hook |

## Test Helper Reference

| Helper | Signature | Purpose |
|--------|-----------|---------|
| `create_verified_finding` | `(**overrides)` | Canonical finding dict |
| `create_project_analysis_fixture` | `(tmp_path, *, variant, project_id, findings_count)` | Write 3 PA artifacts |
| `create_fake_vfs_context` | `(file_map)` | FakeVFSContext from dict |
| `run_autofix_with_apply_gate` | `(mode, findings, ...)` | Engine run with gate mode |
| `run_pipeline_autofix_hook` | `(findings, ...)` | auto_merge=False mode |
| `run_apply_autofix_task` | `(findings, ...)` | auto_merge=True mode |
| `assert_pr_created` | `(fake_gh, ...)` | PR creation assertion |
| `assert_no_pr_created` | `(fake_gh)` | No PR assertion (Tier-3) |
| `assert_auto_merged` | `(fake_gh, count=1)` | Auto-merge assertion |
| `assert_not_auto_merged` | `(fake_gh)` | No auto-merge assertion |
| `assert_tier` | `(result, expected, blocker=None)` | Tier + optional blocker |
| `assert_developer_prompt_contains_use_mcp` | `(result)` | use MCP present |
| `assert_source_origin` | `(result, expected)` | source_origin metadata |
| `assert_all_tier3_have_use_mcp` | `(report)` | Bulk Tier-3 check |
| `get_tier_counts` | `(report)` | Dict of tier counts |
