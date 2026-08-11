# Model Pins — Parity Profile

Documented per Phase 1.3 of the Parity Recovery Plan (2026-05-27).

## Goal

Lock the exact model versions used by the old Claude Agent SDK (`origin/local-develop-v2`) so
that cost comparisons and accuracy comparisons are apples-to-apples. These pins are enforced
in `brain/infra/litellm/litellm_config.yaml` under the `platform-agent-reasoner-parity` and
`platform-agent-fast-parity` model entries.

## SDK Baseline Models (ground truth, from `create_agents.py` on `local-develop-v2`)

| Agent role              | Model used by old SDK   | Anthropic date-tag to pin      | Production alias (default) |
|-------------------------|-------------------------|--------------------------------|----------------------------|
| meta_orchestrator       | claude-sonnet-4-5       | `claude-sonnet-4-5-20250929`   | `agent_reasoner`           |
| architecture            | claude-sonnet-4-5       | `claude-sonnet-4-5-20250929`   | `agent_reasoner`           |
| runtime_configuration   | claude-haiku-4-5        | `claude-haiku-4-5-20251001`    | `agent_fast`               |
| threat_modeler          | claude-sonnet-4-5       | `claude-sonnet-4-5-20250929`   | `agent_reasoner`           |
| untrusted_input_flow    | claude-sonnet-4-5       | `claude-sonnet-4-5-20250929`   | `agent_reasoner`           |
| authorization_invariant | claude-sonnet-4-5       | `claude-sonnet-4-5-20250929`   | `agent_reasoner`           |
| runtime_exposure        | claude-haiku-4-5        | `claude-haiku-4-5-20251001`    | `agent_fast`               |
| state_machine           | claude-haiku-4-5        | `claude-haiku-4-5-20251001`    | `agent_fast`               |
| ai_surface              | claude-haiku-4-5        | `claude-haiku-4-5-20251001`    | `agent_fast`               |
| integrity_boundary      | *did not exist*         | —                              | `agent_fast`               |
| dangerous_capability    | *did not exist*         | —                              | `agent_reasoner`           |
| verification_engine     | claude-sonnet-4-5       | `claude-sonnet-4-5-20250929`   | `verifier`                 |

> **Note:** `integrity_boundary` and `dangerous_capability` do **not** exist in the old SDK.
> They are disabled when `PROJECT_ANALYSIS_PARITY_MODE=1`.
>
> **Production model split** (as of 2026-06-01): 3 specialists on `agent_reasoner` (Sonnet),
> 4 on `agent_fast` (Haiku). Override per-specialist via `THREAT_SPECIALIST_MODEL_OVERRIDES`
> (see `.env.example`). Expected Stage 3 cost reduction: ~30–45% vs all-Sonnet baseline.

## Parity LiteLLM Aliases

Two new model entries were added to `litellm_config.yaml` for parity:

| LiteLLM model name              | Pinned model                     | Used by alias       |
|---------------------------------|----------------------------------|---------------------|
| `platform-agent-reasoner-parity`| `anthropic/claude-sonnet-4-5-20250929` | `agent_reasoner` (parity) |
| `platform-verifier-parity`      | `anthropic/claude-sonnet-4-5-20250929` | `verifier` (parity) |
| `platform-agent-fast`           | `anthropic/claude-haiku-4-5-20251001`  | `agent_fast` (already correct) |

## Generation Parameters

| Parameter   | Old SDK default | Parity target | Notes |
|-------------|----------------|---------------|-------|
| temperature | 1.0            | 1.0           | Claude Agent SDK default; changed from 0.2 in default profile |
| max_tokens  | 16384          | 16384         | Unchanged |

> **TODO:** Confirm old SDK temperature by reading `create_agents.py` on `local-develop-v2`.
> The Claude Agent SDK default is `1.0`; if the SDK code overrode this, update the profile accordingly.
> Until confirmed, the profile uses `1.0` for parity (set by env `PARITY_TEMPERATURE=1.0`).

## How to Activate

Set in the environment before starting the backend worker:

```
PROJECT_ANALYSIS_PARITY_MODE=1
SUBAGENT_INHERIT_PARENT_CONTEXT=false
MANIFEST_SEMANTIC_LLM=off
FP_MEMORY_ENABLED=off
THREAT_MODELER_PHASE_3=auto
MAX_FINDINGS_PARITY_OVERRIDE=1000
```

These flags collectively restore old-SDK behavior for all cost/accuracy levers described in §4
of the parity plan.

## Substitution Notes

- If `claude-sonnet-4-5-20250929` is unavailable from the Anthropic API, substitute
  `claude-sonnet-4-5` (latest alias) and document the date-tag returned in the run metadata.
- If a fallback model is used, the run **does not count** for parity comparison purposes.
