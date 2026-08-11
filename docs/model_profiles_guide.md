# Model Profiles Guide

> How to configure, extend, and switch LLM providers in the CognitivTrust platform.

---

## Concepts

### Alias
A short, feature-stable name for a model role (e.g., `agent_reasoner`, `agent_fast`).
Business logic always calls the alias — never the provider model string directly.

### Profile
A named set of alias-to-model mappings in `config/llm_profiles.yaml` (**canonical, sole copy** — `backend/config/llm_profiles.yaml` was removed as a duplicate).
The active profile is selected via `LLM_PROFILE_ID` environment variable (default: `"default"`).

### Routing Mode
How `ai_runtime.llm_router` reaches the model:
- `litellm_proxy` — all calls go through the Brain LiteLLM proxy (production default)
- `litellm_direct` — calls provider APIs directly via LiteLLM SDK (local dev)
- `openai_compatible` — custom OpenAI-compatible endpoint (air-gapped deployments)

---

## Platform Aliases (Canonical Catalog)

| Alias | Role | Default Model (prod) | Temperature | Vision |
|-------|------|---------------------|-------------|--------|
| `agent_reasoner` | Complex reasoning, orchestration, threat modeling | Claude Sonnet 4 | 0.2 | No |
| `agent_fast` | Sub-agents, classification, quick tasks | Claude Haiku 4.5 | 0.1 | No |
| `verifier` | Deterministic verification, structured output | Claude Sonnet 4 | 0.0 | No |
| `patch_generator` | AutoFix code patch generation | Claude Sonnet 4 | 0.1 | No |
| `context_vision` | PDF/image OCR for Context Pack Builder | Gemini 2.5 Flash | 0.1 | Yes |
| `context_extraction` | Structured text extraction | Gemini 2.5 Flash | 0.15 | No |
| `context_fallback` | Fallback for unstructured/binary docs | Claude 3.5 Haiku | 0.1 | Yes |
| `embedding` | Code/doc semantic search | Voyage Code 3 | — | No |

All aliases must be defined in every profile. Missing aliases cause `AIRuntimeConfigError` at runtime.

---

## Available Profiles

### `default` (Production)
Routes all calls through the Brain LiteLLM proxy.
```yaml
LLM_PROFILE_ID=default  # or omit (this is the default)
```
- Primary: Anthropic Claude models
- Fallback: OpenAI GPT-4o / GPT-4o-mini
- Vision: Google Gemini 2.5 Flash

### `local_dev` (Developer Machines)
Calls provider APIs directly — no proxy required.
```yaml
LLM_PROFILE_ID=local_dev
ANTHROPIC_API_KEY=sk-ant-...
GEMINI_API_KEY=AIza...
```

### `openai` (OpenAI-Only Customer)
All aliases route to OpenAI models. Use when Anthropic access is not available.
```yaml
LLM_PROFILE_ID=openai
LITELLM_BASE_URL=https://your-litellm-proxy
```

### `azure_openai` (Azure Enterprise)
Azure OpenAI deployment. Requires Azure credentials in the LiteLLM proxy.
```yaml
LLM_PROFILE_ID=azure_openai
LITELLM_BASE_URL=https://your-litellm-proxy
```

### `local_customer` (Air-Gapped / On-Premises)
Customer-hosted OpenAI-compatible endpoint (vLLM, Ollama, TGI, LM Studio).
```yaml
LLM_PROFILE_ID=local_customer
CUSTOMER_LLM_BASE_URL=http://10.0.0.5:8000
CUSTOMER_LLM_API_KEY=...
```

### `test` (CI/Testing)
Targets `http://localhost:9999` — all calls must be mocked in tests.

---

## Adding a Custom Profile

Edit `config/llm_profiles.yaml`:

```yaml
profiles:
  my_profile:
    routing_mode: litellm_proxy
    litellm_base_url: ${LITELLM_BASE_URL}
    description: My custom profile for customer X

    aliases:
      agent_reasoner:
        model: my-custom-agent-reasoner   # must exist in litellm_config.yaml
        temperature: 0.2
        max_tokens: 8192
        timeout_seconds: 120
        retries: 2
        supports_tools: true
        supports_json: true
        allow_fallback: true
        fallback_models:
          - my-custom-agent-reasoner-fallback

      agent_fast:
        model: my-custom-agent-fast
        temperature: 0.1
        max_tokens: 4096
        timeout_seconds: 60
        retries: 2
        supports_tools: true
        supports_json: true
        allow_fallback: true

      # ... all other required aliases
```

**Required aliases** (must appear in every profile):
`agent_reasoner`, `agent_fast`, `verifier`, `patch_generator`,
`context_vision`, `context_extraction`, `context_fallback`, `embedding`

---

## Alias Configuration Parameters

```yaml
aliases:
  my_alias:
    model: string         # LiteLLM model name (required)
    fallback_models: []   # Ordered list of fallback model names
    temperature: float    # 0.0 – 1.0
    max_tokens: int       # Maximum completion tokens
    timeout_seconds: int  # Per-request timeout
    retries: int          # Number of retry attempts on failure
    supports_tools: bool  # Model supports function calling
    supports_json: bool   # Model supports JSON output mode
    supports_vision: bool # Model accepts image/PDF inputs
    allow_fallback: bool  # Enable fallback to fallback_models on failure
    api_key_env: string   # Env var name for direct API key (litellm_direct only)
    api_base: string      # Custom API base URL (openai_compatible only)
```

---

## Onboarding a New Customer with a Private Model

1. Confirm the customer's LLM endpoint is OpenAI-compatible.
2. Create a new profile section in `config/llm_profiles.yaml` following the `local_customer` template.
3. Deploy with `LLM_PROFILE_ID=<customer_profile>` and the customer's endpoint/key as env vars.
4. Run smoke tests: `pytest tests/ai_runtime/test_config.py -k "test_load_<customer_profile>_profile"`.
5. Verify audit logs are flowing: `SELECT COUNT(*) FROM llm_call_audit_logs WHERE called_at > NOW() - INTERVAL '5 minutes'`.
