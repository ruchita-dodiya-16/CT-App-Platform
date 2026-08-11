# ADR-008: All LLM calls through LiteLLM proxy — no exceptions

Status: Accepted (V1, week 1)

## Context

LLM provider keys, per-org $ caps, model routing, fallback, and tracing all
need a single chokepoint. Letting individual services call provider SDKs
directly recreates the same secret distribution and cost-tracking bugs we
have seen in production elsewhere.

## Decision

- **Only `litellm-proxy` holds provider keys.** Services point at
  `LITELLM_BASE_URL=http://litellm-proxy:4000`.
- Routing config in `infra/litellm/litellm_config.yaml`:
  - Anthropic primary (Sonnet generator, Haiku critic)
  - OpenAI fallback
  - vLLM air-gapped placeholder for on-prem
- Per-org daily $ cap with alert at 80%.
- Langfuse instrumented at the proxy layer.

## Consequences

- One choke point to rotate keys, revoke a customer, swap a model, or stop
  an over-running run.
- Adds one network hop; sub-millisecond on the same Compose network.
- Air-gapped customers swap the YAML; no code changes.

## Alternatives considered

- Each service uses its own SDK: rejected — secret sprawl, no central cost.
