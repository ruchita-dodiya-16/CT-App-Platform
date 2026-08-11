# AutoFix Validators

Strict validation suite for AutoFix patch candidates.  Every patch proposed by
the engine must pass all validators before it is eligible for TIER_1 or TIER_2
promotion.

---

## Validator Pipeline Overview

`run_strict_validation(...)` in `validation_engine.py` composes seven checks
sequentially:

```
run_strict_validation(language, original_code, modified_code, diff, finding,
                      exploit_context, intent_bounds)
        │
        ├── check_diff_consistency     → diff_consistency
        ├── run_syntax_validation      → syntax
        ├── run_static_validation      → static
        ├── run_semantic_validation    → semantic
        ├── run_patch_safety_validation → safe
        ├── [probe pipeline]           → exploit_replay + exploit_probe_results
        └── run_invariant_validation   → invariants
```

All results are collected into a `ValidationResults` frozen dataclass and
returned together with an `ExploitValidation` object.

---

## Sandbox Abstraction (`sandbox.py`)

Probes execute commands through a **SandboxRunner** rather than calling
`subprocess` directly.  This keeps the test surface clean and allows CI to run
without any external security tools installed.

### Runners

| Runner | Class | When to use |
|--------|-------|-------------|
| **noop** | `NoopSandboxRunner` | Default — CI, local tests.  Never executes anything. |
| **local** | `LocalSubprocessSandboxRunner` | Opt-in for local manual runs.  Executes real commands on the host.  **Not the default.** |
| **dagger_stub** | `DaggerSandboxStub` | Staging placeholder.  Returns `unsupported` results.  Importable without Dagger installed. |
| **firecracker_stub** | `FirecrackerSandboxStub` | Staging placeholder.  Returns `unsupported` results.  Importable without Firecracker installed. |

### Key properties

- `NoopSandboxRunner` returns `SandboxResult(exit_code=0, stdout="", metadata={"noop": True})`.
- All runners catch exceptions internally and return a structured `SandboxResult`
  rather than raising.
- Stubs are importable even when their backing SDK is not installed.

### Configuration

```
AUTOFIX_SANDBOX_RUNNER=noop          # default — safe for CI
AUTOFIX_SANDBOX_RUNNER=local         # opt-in subprocess runner
AUTOFIX_SANDBOX_RUNNER=dagger_stub   # staging placeholder
AUTOFIX_SANDBOX_RUNNER=firecracker_stub
```

### WARNING: `LocalSubprocessSandboxRunner`

This runner executes real shell commands on the host machine.  It must only be
activated explicitly via `AUTOFIX_SANDBOX_RUNNER=local`.  **Never enable it in
CI pipelines or unit tests.**

---

## Exploit Probe Abstraction (`probes/`)

An **ExploitProbe** is a focused, single-purpose security check that inspects a
patched file or web route and determines whether a particular exploit class is
still viable after the fix was applied.

Probes:
1. Declare `applies(context)` — whether this probe is relevant for the finding.
2. Execute via `run(context, sandbox)` — using the `SandboxRunner` interface.
3. Return a structured `ProbeResult` with `status`, `severity`, `detail`,
   `evidence`, and `duration_ms`.

### Supported Probes

| Probe | Name | What it checks |
|-------|------|----------------|
| **NoopProbe** | `noop` | Always applies, always returns `skipped`.  Default for CI. |
| **TruffleHogProbe** | `trufflehog` | Runs `trufflehog filesystem <file>` via sandbox.  Applies to hardcoded-credential findings. |
| **ZAPProbe** | `zap` | Runs `zap-cli quick-scan <url>` via sandbox.  Applies to auth/route findings with a route hint. |

### Configuration

```
AUTOFIX_VALIDATOR_PROBES=noop                # default — CI-safe
AUTOFIX_VALIDATOR_PROBES=noop,trufflehog     # add TruffleHog scan
AUTOFIX_VALIDATOR_PROBES=trufflehog,zap      # staging: both probes
```

Unknown probe names raise a `ValueError` at config-parse time (fail-fast).

---

## Probe Registry (`probes/registry.py`)

`get_configured_probes()` reads `AUTOFIX_VALIDATOR_PROBES` and returns
instantiated probe objects.  When the env var is absent or empty, it returns
`[NoopProbe()]`.

---

## Configuration Flags (`config.py`)

| Env var | Default | Description |
|---------|---------|-------------|
| `AUTOFIX_SANDBOX_RUNNER` | `noop` | Sandbox runner to use. |
| `AUTOFIX_VALIDATOR_PROBES` | `noop` | Comma-separated probe list. |
| `AUTOFIX_EXPLOIT_REPLAY_ENABLED` | `1` | Set to `0` to skip exploit-replay entirely. |
| `AUTOFIX_EXPLOIT_REPLAY_TIMEOUT_SECONDS` | `30` | Per-command sandbox timeout. |
| `AUTOFIX_VALIDATOR_FAIL_ON_PROBE_ERROR` | `0` | When `1`: probe execution errors fail exploit replay (fail-closed). |

All flags are validated at read time; invalid values raise `ValueError` early.

---

## ValidationResults — New Fields (D2-T2)

Three new optional fields were added to `ValidationResults` (backward-compatible
defaults):

| Field | Type | Description |
|-------|------|-------------|
| `exploit_probe_results` | `tuple[dict, ...]` | One dict per probe (serialized `ProbeResult`). |
| `sandbox_metadata` | `dict[str, Any]` | Runner health dict from `sandbox.health()`. |
| `validator_warnings` | `tuple[str, ...]` | Non-fatal warnings (e.g. probe errors in default mode). |

These fields appear in `AutoFixResult.to_dict()["validation_results"]`.

---

## Error Handling

Every code path in sandbox/probe execution is guarded:

| Failure | Behaviour |
|---------|-----------|
| Sandbox timeout | `SandboxResult(timed_out=True)` → probe returns `status="error"` |
| Missing binary | Non-zero exit + empty stdout → probe returns `status="unsupported"` |
| Malformed tool output | JSON decode error → `status="error"` with `raw_stdout_sample` in evidence |
| Sandbox exception | Caught in `run_probe_based_exploit_replay`, stored as `status="error"` |
| Probe exception | Caught in `run_probe_based_exploit_replay`, stored as `status="error"` |
| Unsupported stub | Stub returns `status="unsupported"`, never raises |

When `AUTOFIX_VALIDATOR_FAIL_ON_PROBE_ERROR=0` (default): errors are recorded
as `validator_warnings` without failing the exploit-replay gate.

When `AUTOFIX_VALIDATOR_FAIL_ON_PROBE_ERROR=1`: probe errors trigger
`exploit_replay="fail"` (fail-closed behaviour for high-assurance environments).

---

## D2-T3 LLM Repair Loop Integration

Each `ProbeResult` dict contains all fields the repair loop needs:

```json
{
  "probe_name": "trufflehog",
  "status": "failed",
  "severity": "high",
  "detail": "TruffleHogProbe: 1 secret(s) still detected in patched file",
  "evidence": {"findings_count": 1, "sample": [...]},
  "duration_ms": 120
}
```

The D2-T3 loop can inspect `validation_results.exploit_probe_results` from the
`AutoFixResult.to_dict()` output to understand why a patch failed probe
validation and generate a targeted repair.

---

## Future Context Graph Integration

`ProbeContext.evidence_summary` is typed as `Any` intentionally.  To pass
structured graph evidence to probes:

```python
from project_analysis.Auto.validators.probes.base import ProbeContext

ctx = ProbeContext(
    repo_root=Path("/repo"),
    finding=finding,
    route_hint="/api/admin",
    evidence_summary=my_graph_evidence_object,  # Any typed object, no KG import required
)
validation, ev = run_strict_validation(
    ...,
    probe_context=ctx,
    sandbox_runner=NoopSandboxRunner(),
)
```

The `route_hint` and `entrypoint_hint` fields control `ZAPProbe.applies()`.
Set them from the Context Graph's route/entrypoint extraction without adding
a hard import dependency on the KG module.

---

## Adding a New Probe

1. Create `probes/my_probe.py` implementing `ExploitProbe`.
2. Add `"myprobe": MyProbe` to `_PROBE_REGISTRY` in `probes/registry.py`.
3. Add `"myprobe"` to `VALID_PROBE_NAMES` in `config.py`.
4. Add tests under `tests/test_validator_my_probe.py`.
5. Update this README.
