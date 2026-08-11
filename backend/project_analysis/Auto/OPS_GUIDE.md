# AutoFix Operations Guide

## 1. Overview

AutoFix is the CognitivTrust platform's automated vulnerability fix engine. It classifies security findings, generates deterministic patches, validates them, and opens PRs via the platform's GitHub integration. This guide covers operations, configuration, monitoring, and troubleshooting.

## 2. Architecture

```
User starts Project Analysis
  -> meta_orchestrator_agent.py
    -> AutoFixEngine(project_id, github_client)
      -> Classify findings (T1 ingest + classifier)
      -> Generate patches (codemods / AI reasoner)
      -> Validate (syntax, static, semantic, safety)
      -> Tier assignment (TIER_1 / TIER_2 / TIER_3)
      -> Apply + PR (for TIER_1 auto, TIER_2 if human-approved)
      -> Watchdog (optional, monitors CI post-PR)
```

## 3. Environment Variable Catalog

### Engine Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTOFIX_DRY_RUN` | `false` | Simulate apply without actual file changes, git commits, or PRs |
| `AUTOFIX_ALLOWED_PATTERNS` | *(empty = all allowed)* | Comma-separated list of pattern IDs to restrict auto-apply. Leave unset to allow all patterns |
| `AUTOFIX_ENABLE_WATCHDOG` | `false` | Start a pre-merge watchdog window after opening a PR |

### Orchestration Variables (T2)

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTOFIX_MAX_CONCURRENT` | `4` | Max findings processed concurrently |
| `AUTOFIX_MAX_PRS_PER_MINUTE` | `10` | Orchestration-level PR rate limit |
| `AUTOFIX_MAX_LLM_COST_USD` | `0.0` | Max LLM spend per run (0 = unlimited) |
| `AUTOFIX_ENABLE_EVIDENCE` | `false` | Attach Context Graph evidence (stub) |
| `AUTOFIX_FAIL_FAST` | `false` | Stop on first finding failure |

### Watchdog Variables (T4)

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTOFIX_WATCHDOG_WINDOW_SECONDS` | `300` | Duration of the monitoring window |
| `AUTOFIX_WATCHDOG_POLL_INTERVAL` | `30` | Seconds between poll ticks |
| `AUTOFIX_WATCHDOG_REVERT_ON_RED` | `true` | Auto-revert on first red signal |
| `AUTOFIX_WATCHDOG_DRY_RUN` | `true` | Compute verdicts but skip actual PR close |
| `AUTOFIX_WATCHDOG_REQUIRED_MONITORS` | `ci_status` | Required monitors (comma-separated) |
| `AUTOFIX_WATCHDOG_OPTIONAL_MONITORS` | `static_recheck` | Optional monitors (comma-separated) |

### Validator / Probe Variables (D2-T2)

Activated via `run_strict_validation` in the engine validate stage. Probes run only when exploit replay is enabled.

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTOFIX_EXPLOIT_REPLAY_ENABLED` | `0` | Enable probe-based exploit replay in strict validation |
| `AUTOFIX_VALIDATOR_PROBES` | `noop` | Comma-separated probes: `noop`, `trufflehog`, `zap` |
| `AUTOFIX_SANDBOX_RUNNER` | `noop` | Sandbox backend: `noop`, `local`, `dagger_stub`, `firecracker_stub` |
| `AUTOFIX_EXPLOIT_REPLAY_TIMEOUT_SECONDS` | `30` | Probe/sandbox timeout |
| `AUTOFIX_VALIDATOR_FAIL_ON_PROBE_ERROR` | `0` | Treat probe errors as validation failures |

### LLM Gateway Variables (D2-T3)

| Variable | Default | Description |
|----------|---------|-------------|
| `AUTOFIX_LLM_ENABLED` | `0` | Route AI patch stage through D2 `run_llm_fix_pipeline` |
| `AUTOFIX_LLM_PROVIDER` | `fake` | `fake` (offline) or `litellm` (production) |
| `AUTOFIX_LLM_MODEL` | `` | Model name for LiteLLM provider |
| `AUTOFIX_LLM_MAX_CANDIDATES` | `3` | Multi-candidate generation limit |
| `AUTOFIX_LLM_MAX_REPAIR_ROUNDS` | `3` | Repair loop iterations |


These variables have been removed. Their functionality is now always-on:

| Removed Variable | Replacement |
|-----------------|-------------|
| `AUTOFIX_MAX_PRS_PER_RUN` | No per-run limit. Use `AUTOFIX_MAX_PRS_PER_MINUTE` for rate limiting |
| `AUTOFIX_ENABLE_AUTO_APPLY_TIER1` | Always enabled. Use `AUTOFIX_DRY_RUN=1` for simulation |
| `AUTOFIX_ENABLE_PR` | PRs always created after successful apply |
| `AUTOFIX_ENABLE_TIER2_APPROVED_APPLY` | Human approval via `approved_tier2_finding_ids` is the gate |

## 4. Feature Flag Matrix

See `ops/feature_flags.py` for the programmatic matrix. Key flags:

- **Dry Run** (`AUTOFIX_DRY_RUN`): Safe simulation mode
- **Allowed Patterns** (`AUTOFIX_ALLOWED_PATTERNS`): Pattern-level restriction
- **Enable Watchdog** (`AUTOFIX_ENABLE_WATCHDOG`): Post-PR CI monitoring
- **Watchdog Dry Run** (`AUTOFIX_WATCHDOG_DRY_RUN`): Safe watchdog simulation
- **Enable Evidence** (`AUTOFIX_ENABLE_EVIDENCE`): Context Graph (stub)
- **Fail Fast** (`AUTOFIX_FAIL_FAST`): Stop on first error

## 5. Tier Classification

| Tier | Behavior |
|------|----------|
| TIER_1 | Deterministic, safe, validated patch. Auto-applied + PR opened |
| TIER_2 | Requires human review. Patch produced but not applied unless approved |
| TIER_3 | No automated fix available. Manual remediation required |

## 6. Dry Run / Simulation

Set `AUTOFIX_DRY_RUN=1` to enter simulation mode:
- Patches are generated and validated normally
- No files are modified on disk
- No git commits or PRs are created
- Results show `strategy="tier1_dry_run_simulated"` and `apply_status="simulated"`
- The watchdog is not started (no PR to watch)

For watchdog-only dry run, set `AUTOFIX_WATCHDOG_DRY_RUN=true`:
- Monitors run and verdicts are computed
- PRs are NOT closed or commented on

## 7. GitHub Authentication

AutoFix uses the platform's existing GitHub integration. No manual tokens required.

**Production path:**
1. User connects GitHub in the platform UI
2. Platform stores GitHub App installation
3. `meta_orchestrator_agent.py` calls `_resolve_github_client(org_id, ...)`
4. `VCSIntegrationService` returns short-lived installation access tokens
5. `GitHubClient` uses the token for PR creation, status checks, and comments

**Troubleshooting:**
- `GitHubCredentialUnavailable`: No GitHub integration for this org. User needs to connect GitHub in settings.
- `GitHubPermissionError`: Installation missing required permissions (PRs, checks, statuses).
- `GitHubRateLimitError`: API rate limit hit. Reduce `AUTOFIX_MAX_PRS_PER_MINUTE`.

## 8. Health and Status

Use `get_autofix_health()` from `project_analysis.Auto.ops` for a comprehensive status:

```python
from project_analysis.Auto.ops import get_autofix_health
health = get_autofix_health()
```

Returns a serializable dict with: ingest health, orchestration health, GitHub apply health, watchdog health, config status, and metrics snapshot. Never exposes secrets or tokens.

## 9. Metrics

Internal metrics via `project_analysis.Auto.ops.metrics`:

```python
from project_analysis.Auto.ops import increment_counter, observe_duration, get_metrics_snapshot

increment_counter("findings_processed", labels={"tier": "TIER_1"})
observe_duration("patch_generation_ms", 150.5, labels={"pattern_id": "hardcoded_secret"})
snapshot = get_metrics_snapshot()
```

- Thread-safe counters and duration observers
- Label cardinality guard (max 50 unique label combinations per metric)
- Only safe label names accepted: `tier`, `pattern_id`, `stage`, `status`, `strategy`, `project_id`, `language`, `monitor_name`, `decision`

## 10. Structured Logging

```python
from project_analysis.Auto.ops import get_autofix_logger, log_event, log_error

logger = get_autofix_logger("my_module")
log_event(logger, operation="apply", stage="patch", status="ok", project_id=5)
log_error(logger, operation="apply", error=exc, stage="pr_creation")
```

- Uses `structlog` when available, falls back to stdlib `logging`
- All fields are redacted before emission
- No secrets in log output

## 11. Secret Redaction

```python
from project_analysis.Auto.ops import redact_secrets, redact_mapping, safe_error_message

safe_text = redact_secrets("Bearer ghs_secrettoken123")
safe_dict = redact_mapping({"db_url": "postgres://user:pass@host/db"})
safe_err = safe_error_message(exc)
```

Covers: GitHub tokens, Bearer/Basic auth headers, DB URLs with passwords, API keys, AWS secrets, private keys, webhook secrets, generic secret/password/token patterns.

## 12. RBAC Approval Hook

Tier 2 auto-apply requires human approval (passing finding IDs). An optional RBAC layer can be enabled:

```python
# Enable RBAC: set AUTOFIX_ENABLE_TIER2_RBAC=1
from project_analysis.Auto.ops import can_approve_tier2_apply
result = can_approve_tier2_apply(user_id="user123", finding_id="f_001")
```

- Default (RBAC off): passthrough to existing behavior
- Default (RBAC on): deny with `reason="rbac_not_configured"`
- Subclass `AutoFixApprovalPolicy` to integrate with platform auth

## 13. Watchdog Pre-Merge Monitoring

When `AUTOFIX_ENABLE_WATCHDOG=true`, the engine starts a background watchdog after opening a PR:

1. Polls CI status every `AUTOFIX_WATCHDOG_POLL_INTERVAL` seconds
2. For up to `AUTOFIX_WATCHDOG_WINDOW_SECONDS` seconds
3. If CI fails and `AUTOFIX_WATCHDOG_REVERT_ON_RED=true`, closes the PR
4. If `AUTOFIX_WATCHDOG_DRY_RUN=true` (default), logs the verdict but does not close

## 14. Local Development Setup

```bash
cd platform/backend
pip install -r requirements.txt

# Run AutoFix in dry-run mode (no actual changes):
python -m project_analysis.Auto.run_autofix --no-apply \
  --threat-model path/to/threat_model.json

# Run with apply (creates PRs if GitHub is configured):
python -m project_analysis.Auto.run_autofix \
  --threat-model path/to/threat_model.json

# Approve Tier 2 findings:
python -m project_analysis.Auto.run_autofix \
  --threat-model path/to/threat_model.json \
  --approve-tier2 finding_id_1,finding_id_2
```

No external services required for local testing. GitHub PRs require a connected GitHub account in the platform.

## 15. Staging Deployment

In staging, set environment variables as needed:

```bash
export AUTOFIX_DRY_RUN=false
export AUTOFIX_ENABLE_WATCHDOG=true
export AUTOFIX_WATCHDOG_DRY_RUN=true    # safe until validated
```

The engine reads env vars at construction time. No restart required for different runs.

## 16. Production Deployment

Zero-configuration production defaults:
- `AUTOFIX_DRY_RUN=false` (real fixes)
- All patterns allowed (no `AUTOFIX_ALLOWED_PATTERNS` needed)
- PRs always created
- Watchdog disabled by default (enable when CI is stable)
- Watchdog dry-run on by default (safe even if accidentally enabled)

## 17. Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| No PRs created | `AUTOFIX_DRY_RUN=1` | Set to `0` or unset |
| Tier 1 fix downgraded to Tier 2 | Validation failed or diff too large | Check validation_results in output |
| "Pattern not in allowed scope" | `AUTOFIX_ALLOWED_PATTERNS` is too restrictive | Unset the variable |
| Watchdog not starting | `AUTOFIX_ENABLE_WATCHDOG` not set | Set to `true` |
| GitHub auth failed | No platform integration | Connect GitHub in platform settings |

## 18. Context Graph Integration (Future)

The `EvidenceProvider` stub in `orchestration/evidence.py` is the integration point for the future Context Graph. When implemented:
- Set `AUTOFIX_ENABLE_EVIDENCE=true`
- Subclass `EvidenceProvider` to return real evidence
- Evidence is attached to each finding before processing

## 19. Security Review Checklist

- [ ] All secrets redacted in logs, metrics, health output
- [ ] GitHub tokens never in error messages or metadata
- [ ] PR bodies contain no credentials
- [ ] Watchdog comments contain no tokens
- [ ] Health endpoints expose yes/no for auth, not tokens
- [ ] RBAC default is deny (when enabled)
- [ ] Dry-run defaults are safe (true for watchdog)
- [ ] Pattern allowlist defaults to all (no silent blocking)
- [ ] Tier 2 requires explicit human approval
- [ ] Auto-revert only targets `autofix/*` branches

## 20. Package Structure

```
project_analysis/Auto/
  ops/
    __init__.py          # Package exports
    config.py            # AutoFixOpsConfig, load, validate
    feature_flags.py     # FeatureFlagMatrix, documentation
    health.py            # Health/status functions
    logging.py           # Structured logging helpers
    metrics.py           # Internal metrics (counters, durations)
    rbac.py              # RBAC approval hook placeholder
    redaction.py         # Extended secret redaction
  OPS_GUIDE.md           # This file
```
