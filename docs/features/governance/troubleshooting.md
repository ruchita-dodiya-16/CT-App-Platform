---
title: Governance — Troubleshooting
tags: [governance, troubleshooting, blocklist, ai-agent, traces, verdict]
---

# Governance — Troubleshooting

## All Actions Are Being Blocked

**Likely cause**: An overly broad blocklist pattern is matching too many events.

**Fix**:

1. Navigate to **Governance → Settings → Admin Blocklist**
2. Review each pattern — look for patterns that could match common commands
3. Test a pattern against sample payloads before adding it
4. Remove or narrow the problematic pattern
5. Switch to **Monitor** mode temporarily to see what would be blocked without actually blocking it

---

## Governance Isn't Evaluating Actions

**Symptoms**: Hooks fire but no traces appear in **Governance → Traces**.

**Check list**:

1. **Backend reachable**: The MCP Gateway needs to reach the backend. `curl {BACKEND_URL}/health` should return `{"ok": true}`.
2. **Governance config exists**: Every org should have a `GovernanceConfig`. If missing, it's auto-created on next plugin connection — or call `POST /v1/governance/config` to initialize manually.
3. **Event type recognized**: Unknown event types default to blocklist-only evaluation, which still creates a trace. If no trace at all, the hook may not be firing.
4. **IDE plugin connected**: Verify the IDE plugin shows as connected in **Integrations**.

---

## AI Agent Returns Errors (No Verdict)

**Symptom**: Traces show `verdict: allow` with an error note, or no AI analysis in the trace.

**Cause**: The AI agent call failed — usually missing or invalid `ANTHROPIC_API_KEY`.

**Fix**:
1. Verify `ANTHROPIC_API_KEY` is set in `.env` and services are restarted
2. Check backend logs: `docker compose logs backend | grep anthropic`
3. If fail-open is enabled (`fail_open: true`), the action is allowed on agent failure — this is the expected safe default
4. Set `fail_open: false` if you want to block when the agent is unreachable

---

## Traces Show Warn but Nothing Is Blocked

**Cause**: The org is in **Monitor** mode. In Monitor mode, even AI-detected violations result in `warn` (not `block`) — only hard blocklist matches produce `block`.

**Fix**: Switch to **Enforce** mode at **Governance → Settings**.

---

## Blocklist Pattern Not Matching as Expected

**Cause**: Regex escaping differences, or the pattern is being evaluated against a different field than expected.

**Debugging**:

```bash
# Test a pattern locally (Python)
import re
pattern = r"rm\s+-rf"
payload = "rm -rf /tmp/old"
print(bool(re.search(pattern, payload)))  # True
```

- Patterns are matched against the full serialized event payload (JSON string), not just the command field
- Use `re.search()` semantics (not `re.fullmatch()`) — partial matches count
- Escape backslashes in the API: `\\s+` in JSON represents the regex `\s+`

---

## Trace Buffer Not Flushing

**Symptom**: Traces appear in Redis but not in `agent_traces` PostgreSQL table.

**Cause**: The Celery Beat `flush_governance_traces` task is not running.

**Fix**:
```bash
docker compose logs celery-beat | grep flush_governance_traces
docker compose restart celery-beat
```

The flush task runs every 60 seconds. If the beat schedule is corrupt:
```bash
docker compose down celery-beat
rm -rf ./volumes/celerybeat
docker compose up -d celery-beat
```

---

## Dashboard Shows No Data

**Symptom**: Governance → Dashboard is empty despite hooks firing.

**Cause**: Telemetry counters aggregate from `agent_traces`. If the trace buffer hasn't flushed yet, counters may be stale.

**Fix**: Wait 60–120 seconds for the flush cycle, then refresh. If still empty, check the Celery Beat logs.

---

## See Also

- [Governance Developer Guide](developer-guide.md)
- [Background Tasks — trace flush](../background-tasks/developer-guide.md)
- [Operations Troubleshooting](../../operations/troubleshooting.md)
