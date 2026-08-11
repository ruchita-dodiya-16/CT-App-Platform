# AI Engineering Metrics — Developer Guide

How to work with the AI Engineering Metrics data layer in the backend.

## Data Models

### `AgentTrace` (governance_models.py)

Immutable audit log of every IDE hook event. One row per hook call.

**Phase 1 columns** (always populated):

| Column | Type | Description |
|--------|------|-------------|
| `conversation_id` | VARCHAR(255) | IDE conversation/session identifier |
| `model_id` | VARCHAR(100) | LLM model name |
| `input_tokens` | INTEGER | Prompt tokens consumed |
| `output_tokens` | INTEGER | Completion tokens generated |
| `estimated_cost_usd` | NUMERIC(10,6) | Computed via model pricing table |
| `prompt_hash` | VARCHAR(64) | SHA-256 of prompt for retry detection |
| `feature_tag` | VARCHAR(255) | Extracted from branch name |
| `hook_latency_ms` | INTEGER | Client-side measurement before POST |
| `retry_of_trace_id` | INTEGER | FK to prior trace (same prompt_hash) |

**Phase 1 Enhancement columns** (populated where available):

| Column | Type | Description |
|--------|------|-------------|
| `generation_id` | VARCHAR(255) | Cursor generation UUID |
| `composer_mode` | VARCHAR(20) | `agent` / `ask` / `edit` |
| `is_background_agent` | BOOLEAN | Background agent flag |
| `transcript_path` | VARCHAR(500) | Path to JSONL session transcript |
| `cursor_version` | VARCHAR(50) | IDE version |
| `prompt_intent` | VARCHAR(50) | AI-classified intent category |
| `prompt_complexity` | VARCHAR(20) | `simple` / `moderate` / `complex` / `architectural` |
| `intent_confidence` | NUMERIC(3,2) | 0.0–1.0 confidence score |
| `context_tokens` | INTEGER | Context window tokens used |
| `context_window_size` | INTEGER | Total context window capacity |
| `context_usage_pct` | NUMERIC(5,2) | Percentage of context used |
| `tool_duration_ms` | INTEGER | Time spent in tool execution |
| `tool_output_summary` | VARCHAR(200) | Summary of tool results |
| `stop_status` | VARCHAR(20) | How the agent stopped |
| `loop_count` | INTEGER | Number of agent loops |
| `attachments_count` | INTEGER | Files attached as context |

### `DevSession` (metrics_models.py)

Aggregated session-level metrics. One row per `conversation_id`.

**Phase 1 Enhancement columns:**

| Column | Type | Description |
|--------|------|-------------|
| `composer_mode` | VARCHAR(20) | Primary mode used in session |
| `is_background_agent` | BOOLEAN | — |
| `end_reason` | VARCHAR(50) | Why the session ended |
| `session_duration_ms` | INTEGER | Total wall-clock duration |
| `dominant_intent` | VARCHAR(50) | Most common intent in session |
| `context_compactions` | INTEGER | Number of context truncations |
| `total_tool_calls` | INTEGER | Cumulative tool executions |
| `total_file_edits` | INTEGER | Cumulative file writes/edits |
| `subagent_count` | INTEGER | Number of subagent spawns |
| `work_category` | VARCHAR(50) | AI-classified work type |
| `work_summary` | VARCHAR(255) | 3-7 word AI-generated summary |
| `effectiveness_score` | NUMERIC(3,2) | 0.0–1.0 session effectiveness |

### `TraceRelationship` (metrics_models.py)

Typed edges for the Context Graph seed. Stores relationships as an adjacency list.

```
session  --[prompted]-->  trace
trace    --[generated]--> file_edit
trace    --[used]-------> tool
```

| Column | Description |
|--------|-------------|
| `source_type` | `session` / `trace` / `file_edit` / `tool` |
| `source_id` | String ID of the source node |
| `target_type` | Same set as source_type |
| `target_id` | String ID of the target node |
| `relationship` | `prompted` / `generated` / `used` |
| `metadata_json` | Free-form context (file paths, durations, etc.) |

## Services

### `services/metrics/prompt_classifier.py`

Two-layer hybrid classifier:

```python
# HOT PATH — deterministic, <2ms, always runs
intent, confidence = classify_intent(prompt, tool_name, file_path, attachments)
complexity = score_complexity(attachments_count, context_tokens, prompt_length, composer_mode)

# WARM PATH — AI-powered, runs async via Celery
result = classify_intent_with_ai(prompt=..., tool_name=..., ...)
# Returns: {intent, intent_confidence, complexity, work_type, reasoning, source}
```

Intent categories: `code_generation`, `debugging`, `refactoring`, `testing`, `documentation`, `architecture`, `devops`, `security`, `code_review`, `learning`, `unknown`

Complexity levels: `simple`, `moderate`, `complex`, `architectural`

### `services/metrics/feature_tagger.py`

Deterministic regex extraction from branch names:

```python
tag = extract("feature/PROJ-123-add-oauth")          # → "PROJ-123"
tag = extract_with_fallback("feature/user-auth")     # → "user-auth" (sanitized fallback)
category = classify_work_type(prompt_intents=["debugging"], branch_name="fix/BUG-001")
```

### `services/metrics/feature_tag_agent.py`

LLM-powered session enrichment (async, post-finalization):

```python
# Classifies work type + generates summary + effectiveness score
work = enrich_session_work_classification(
    conversation_id="conv-123",
    branch_name="feature/PAY-001",
    prompt_intents=["code_generation", "debugging"],
    file_paths=["src/payments/stripe.py"],
    ...
)
# Returns: {work_category, work_summary, effectiveness_score, source}

# Extracts feature tags from multi-signal context
tags = enrich_feature_tags(
    branch_name="feature/PAY-001",
    prompt_texts=["Implement Stripe checkout"],
    ...
)
# Returns: {feature_tags, initiative, tag_source, confidence, source}
```

### `services/metrics/session_manager.py`

Session lifecycle management:

```python
# Create or update session (idempotent)
session = upsert_session(db, org_id, user_id, conversation_id, ...,
                         event_type="postToolUse",  # increments total_tool_calls
                         prompt_intent="debugging")

# Finalize on session end
finalize_session(db, conversation_id, status="completed",
                 end_reason="user_stopped", session_duration_ms=72000)
```

Event type → counter mapping:

| Event | Counter incremented |
|-------|---------------------|
| `postToolUse`, `afterShellExecution` | `total_tool_calls` |
| `afterFileEdit` | `total_file_edits` |
| `subagentStart` | `subagent_count` |
| `preCompact` | `context_compactions` |

### `services/metrics/relationship_builder.py`

Context Graph edge creation:

```python
link_trace_to_session(db, org_id, trace_id, conversation_id, event_type)
link_trace_to_file_edit(db, org_id, trace_id, file_path)
link_trace_to_tool_use(db, org_id, trace_id, tool_name, duration_ms)
```

### `services/metrics/model_pricing.py`

Cost calculation for 33+ models:

```python
cost = compute_cost_usd("claude-sonnet-4-5", input_tokens=3200, output_tokens=1100)
# Returns: 0.0261 (USD)
```

## AI Engine

All LLM agents live in `backend/ai_engine/metrics_intelligence/`:

```
metrics_intelligence/
├── __init__.py
├── agent_definitions.py       # AgentDefinition map (3 agents)
├── sdk_runner.py              # Claude Agent SDK runner + run_json_agent()
└── agent_helpers/
    ├── prompt_intent_classifier.py   # 11-category intent + complexity prompt
    ├── session_work_classifier.py    # Session work type + effectiveness prompt
    └── feature_tag_enricher.py      # Feature tag extraction prompt
```

Default model for all agents: `claude-haiku-4-5`

Override per agent via env:
```
METRICS_INTELLIGENCE_MODEL_PROMPT_INTENT_CLASSIFIER=claude-sonnet-4-5
METRICS_INTELLIGENCE_MODEL_SESSION_WORK_CLASSIFIER=claude-haiku-4-5
METRICS_INTELLIGENCE_MODEL_FEATURE_TAG_ENRICHER=claude-haiku-4-5
METRICS_INTELLIGENCE_SDK_MODEL=claude-haiku-4-5  # global fallback
```

## Async Task Pipeline

```
tasks/metrics_intelligence_tasks.py

run_prompt_intent_enrichment(trace_id, prompt, ...)
  → classify_intent_with_ai()
  → updates AgentTrace.prompt_intent, intent_confidence, prompt_complexity

run_session_enrichment(session_id, conversation_id, ...)
  → enrich_session_work_classification()  → updates DevSession
  → enrich_feature_tags()                 → backfills AgentTrace.feature_tag
```

Tasks run on the `low_priority` Celery queue. Failures are caught and logged — they never affect hook response latency.

**Celery registration** — `tasks.metrics_intelligence_tasks` is included in `celery_app.py`:
```python
# celery_app.py
include=["tasks.metrics_intelligence_tasks"]
task_routes={"tasks.metrics_intelligence_tasks.*": {"queue": "low_priority"}}
```

## Database Migrations

| Migration | Purpose |
|-----------|---------|
| `020_ai_analytics_enrichment.py` | +16 cols `agent_traces`, +12 cols `dev_sessions`, `trace_relationships` table |
| `021_pr_phase2_columns.py` | +`source_branch`, `deployed_at`, `deployment_environment`, `was_reverted`, `reverted_at` on `pr_analysis_runs` |

Run: `alembic upgrade head`

## Phase 2 Compatibility — `PRAnalysisRun` Extensions

Migration `021` adds the columns required by Phase 2's Metrics Engine before Phase 2 implementation begins:

| Column | Type | Purpose |
|--------|------|---------|
| `source_branch` | VARCHAR(255) | The feature/fix branch the PR was opened **from**. Join key for Pre-PR/Post-PR split: `agent_traces.branch_name == pr_analysis_runs.source_branch` |
| `deployed_at` | TIMESTAMP | Set by deployment webhook handler when the commit reaches an environment |
| `deployment_environment` | VARCHAR(100) | `production` / `staging` / etc. |
| `was_reverted` | BOOLEAN | Set by revert-commit detection in `webhook_tasks.py` |
| `reverted_at` | TIMESTAMP | Timestamp of the revert commit |

**Populated by** the PR-opened webhook handler (`webhook_tasks.py`). The Phase 2 implementation reads these for DORA lead-time, quality metrics, and Pre-PR/Post-PR split queries.

**Phase 2 Pre-PR join pattern**:
```python
pre_pr_traces = (
    db.query(AgentTrace)
    .join(PRAnalysisRun, AgentTrace.branch_name == PRAnalysisRun.source_branch)
    .filter(AgentTrace.created_at < PRAnalysisRun.created_at, ...)
)
```

## Testing

```bash
# Run existing Phase 1 + P1E unit test suite
cd backend
python -m pytest tests/test_feature_tagger.py tests/test_policy_engine.py \
  tests/test_policy_engine_metrics.py tests/test_session_manager.py \
  tests/test_metrics_models.py -v

# Run Phase 2 compatibility manual test (all 30 checks)
python /tmp/test_phase2_compat.py

# Run all PR analysis + policy engine tests (194 tests)
python -m pytest tests/test_pr_analysis_service.py tests/test_pr_analysis_concurrency.py \
  tests/test_pr_analysis_fanout.py tests/test_policy_engine_metrics.py \
  tests/test_webhook_tasks_coverage.py tests/test_pr_analysis_tasks.py -q
```

Results: **194 unit tests — all pass. 30/30 manual Phase 2 compatibility checks — all pass.**
