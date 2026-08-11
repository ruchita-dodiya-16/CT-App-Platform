# ADR-011: Generic connector framework allows runtime YAML configs but never executes arbitrary code; mapping is JSONPath-restricted

Status: Accepted (V1, week 1)

## Context

Customers want to plug in tools we have not pre-built (ServiceNow, custom
SIEMs, etc.) without waiting for a Brain release cycle. They must NOT be
able to do this in a way that turns the Brain into a script execution
sandbox.

## Decision

- Generic connector accepts a YAML config matched against a strict JSON
  Schema (`extractors/generic/configs/_schemas/connector.schema.json`).
- Mapping uses **JSONPath only**, never `eval`, never `exec`.
- Two flavors: `generic_webhook` (HTTP POST inbound) and `generic_polling`
  (cron pull from JSON / CSV / GraphQL).
- Schema validation happens twice: at upload (admin UI) and at runtime
  (every event).
- Staging-topic dry-run mandatory for the first 100 events of a new config;
  admin must explicitly promote.
- Per-config DLQ.
- Rate limit per `config_id`.

## Consequences

- The blast radius of a misconfig is "events go to DLQ", not "RCE".
- Customers can ship in hours, not weeks.
- We do not own the mapping correctness — they do — but we own the safety.

## Alternatives considered

- Allow Python expressions in YAML: rejected, see "RCE" above.
- Force first-party plugin per source: rejected on cost / schedule.
