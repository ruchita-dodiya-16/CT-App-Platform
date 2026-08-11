# Agent Trace Integration Guide

This guide is for teams integrating CognitivTrust Agent Trace reporting from an IDE agent, automation, MCP client, or Postman.

There are two related flows:

- **Committed-code attribution**: use `POST /v1/metrics/agent-trace` or MCP `report_agent_trace` after an AI-assisted commit. This records which files/line ranges were AI, human, or mixed authored.
- **Live IDE governance trace**: use `POST /v1/governance/policies/analyze` during IDE/hook events. This records hot-path agent events and returns `allow`, `warn`, or `block`.

## Base URLs

Use the URL that matches the deployment:

```text
Direct backend:  http://localhost:8000/v1
Proxy/API route: https://<host>/api/v1
MCP proxy:       https://<host>/mcp/mcp
```

In Postman, define:

```text
api_base = https://<host>/api
token = <JWT>
repo = CognitivTrust/platform
```

Headers for REST calls:

```http
Authorization: Bearer {{token}}
Content-Type: application/json
```

The JWT must include organization context. The attribution endpoint requires metrics write access and repository access. The governance analyze endpoint requires governance analyze access.

## Flow 1: Committed-Code Attribution

Use this after the AI has produced code and the change has commit metadata.

Endpoint:

```http
POST {{api_base}}/v1/metrics/agent-trace
```

Postman body:

```json
{
  "conversation_id": "cursor-session-123",
  "repo_name": "{{repo}}",
  "commit_sha": "abcdef1234567890",
  "pr_number": 215,
  "files": [
    {
      "file_path": "backend/services/auth.py",
      "start_line": 10,
      "end_line": 42,
      "contributor_type": "ai",
      "model_id": "claude-sonnet-4-5",
      "content_hash": "a3f7d2e1b8c4"
    },
    {
      "file_path": "backend/tests/test_auth.py",
      "start_line": 1,
      "end_line": 80,
      "contributor_type": "mixed",
      "model_id": "claude-sonnet-4-5",
      "content_hash": "c9b1a4f2e7d3"
    }
  ]
}
```

Expected response:

```json
{
  "ok": true,
  "inserted": 2,
  "conversation_id": "cursor-session-123"
}
```

Validation rules:

- `files` accepts up to 500 entries.
- `file_path` is required for each file entry.
- `contributor_type` must be one of `ai`, `human`, or `mixed`.
- `commit_sha` is optional, but when provided it must be a 7 to 64 character hex SHA.
- Do not send source code in this payload. Send file path, line range, attribution type, model, and content hash only.

This writes attribution rows used for AI code ratio, durability, and survival metrics.

## Flow 2: Live IDE Governance Trace

Use this for live agent events such as prompt submission, file edits, shell commands, and agent responses.

Endpoint:

```http
POST {{api_base}}/v1/governance/policies/analyze
```

Postman body:

```json
{
  "event_type": "afterFileEdit",
  "hook_event_name": "afterFileEdit",
  "agent_name": "cursor",
  "ide_source": "cursor",
  "conversation_id": "cursor-session-123",
  "repo_name": "{{repo}}",
  "branch_name": "CT-Brain",
  "commit_sha": "abcdef1234567890",
  "working_directory": "/Users/dev/platform",
  "workspace_path": "/Users/dev/platform",
  "user_email": "dev@example.com",
  "file_path": "backend/services/auth.py",
  "code_snippet": "def authenticate_user(...): ...",
  "tool_name": "edit_file",
  "model_id": "claude-sonnet-4-5",
  "input_tokens": 1200,
  "output_tokens": 450,
  "generation_outcome": "accepted",
  "hook_latency_ms": 35,
  "generation_id": "gen-123",
  "composer_mode": "agent",
  "is_background_agent": false,
  "cursor_version": "0.50.0",
  "tool_duration_ms": 1800,
  "tool_output_summary": "Edited auth service and tests",
  "stop_status": "completed",
  "loop_count": 1,
  "context_tokens": 42000,
  "context_window_size": 200000,
  "context_usage_percent": 21.0
}
```

Expected response:

```json
{
  "verdict": "allow",
  "violations": [],
  "trace_id": "<trace-id>",
  "message": "Allowed"
}
```

Possible verdicts:

- `allow`: event is accepted.
- `warn`: event is allowed with guidance or policy warnings.
- `block`: event should be blocked by the client.

## MCP Tool Integration

Cursor MCP config:

```json
{
  "mcpServers": {
    "cognitivtrust": {
      "type": "streamableHttp",
      "url": "https://localhost/mcp/mcp",
      "headers": {
        "Authorization": "Bearer <YOUR_JWT>"
      }
    }
  }
}
```

Tool call:

```typescript
await mcp.callTool("report_agent_trace", {
  conversation_id: "cursor-session-123",
  repo_name: "CognitivTrust/platform",
  commit_sha: "abcdef1234567890",
  pr_number: 215,
  files: [
    {
      file_path: "backend/services/auth.py",
      start_line: 10,
      end_line: 42,
      contributor_type: "ai",
      model_id: "claude-sonnet-4-5"
    }
  ]
});
```

The MCP `report_agent_trace` tool calls the same backend attribution path as `POST /v1/metrics/agent-trace`.

## Suggested Event Mapping

Use these mappings when integrating an IDE hook or automation:

| Agent event | Endpoint | Important fields |
| --- | --- | --- |
| Prompt submitted | `/v1/governance/policies/analyze` | `event_type`, `prompt`, `conversation_id`, `model_id`, `repo_name`, `branch_name` |
| File edited | `/v1/governance/policies/analyze` | `event_type`, `file_path`, `code_snippet`, `tool_name`, `generation_outcome` |
| Shell command run | `/v1/governance/policies/analyze` | `event_type`, `command`, `exit_code`, `tool_duration_ms` |
| Agent response completed | `/v1/governance/policies/analyze` | `event_type`, `prompt`, `tool_output_summary`, `stop_status`, `loop_count` |
| Commit completed | `/v1/metrics/agent-trace` or MCP `report_agent_trace` | `conversation_id`, `repo_name`, `commit_sha`, `pr_number`, `files` |

## Verification

Verify committed-code attribution:

```sql
SELECT id, conversation_id, repo_name, file_path, contributor_type, model_id, commit_sha, pr_number
FROM code_attributions
ORDER BY id DESC
LIMIT 10;
```

Verify live governance traces:

```sql
SELECT id, event_type, agent_name, repo_name, branch_name, verdict, model_id, created_at
FROM agent_traces
ORDER BY created_at DESC
LIMIT 10;
```

Verify via API:

```http
GET {{api_base}}/v1/governance/telemetry/traces?page=1&page_size=10
Authorization: Bearer {{token}}
```

Optional filters:

```text
event_type=afterFileEdit
verdict=warn
agent_name=cursor
repo_name=CognitivTrust/platform
branch_name=CT-Brain
user_email=dev@example.com
```

## Common Integration Notes

- Use `/v1/metrics/agent-trace` for attribution after commit.
- Use `/v1/governance/policies/analyze` for live IDE events and governance decisions.
- `report_agent_trace` does not replace hot-path governance traces; it is mainly for committed-code attribution.
- Keep payloads content-light. Avoid sending full source files unless the governance analyze flow specifically needs a small `code_snippet`.
- Always include `conversation_id` when available. It links sessions, commits, and trace relationships.
- Include `branch_name` for PR metrics and pre/post PR attribution.
- Include `model_id`, token counts, and outcome fields when available so metrics can compute spend and acceptance.
