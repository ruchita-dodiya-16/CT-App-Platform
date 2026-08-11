# PRS Internal Subsystems

## v2 scope

PRS v2 includes one internal-only data collection path: the usage-event sink in `backend/brain/api/brain_api/services/prs_signal_sink.py`.

- It records broker render observations into `prs_internal_decision_signals`.
- It is enabled only when `PRS_SIGNAL_SINK_ENABLED=true`.
- It writes with the `brain_internal_worker` database role.
- It has no public route, OpenAPI entry, browser UI entry point, Slack command, CI check surface, or MCP entry point.

## Deferred to v3

The following subsystems are intentionally deferred and are not implemented or wired in v2:

- projector
- outcome joiner
- uncertainty sampler
- calibration writer
- weight promotion

The corresponding flags remain declared with default `false` so a later v3 rollout can wire them additively:

- `PRS_SIGNAL_PROJECTOR_ENABLED`
- `PRS_OUTCOME_JOINER_ENABLED`
- `PRS_OUTCOME_JOIN_INTERVAL_S`
- `PRS_ACTIVE_LEARNING_ENABLED`
- `PRS_WEIGHTS_CALIBRATION_ENABLED`
- `PRS_WEIGHTS_PROMOTION_ENABLED`
