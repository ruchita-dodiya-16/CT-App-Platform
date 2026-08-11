---
title: Hook Protocol — Testing Guide (Claude Code & Cursor)
tags:
  [
    hooks,
    testing,
    claude-code,
    cursor,
    pre-tool-use,
    post-tool-use,
    mock-backend,
    harness,
    protocol,
  ]
---

# Hook Protocol — Testing Guide (Claude Code & Cursor)

This guide covers the **Node.js hook protocol harness** at
`extension/tests/hook-protocol/`. It validates that `extension/sidecar/hook.js`
speaks the correct protocol for each IDE:

| IDE          | Detection                         | Harness entry point              |
| ------------ | --------------------------------- | -------------------------------- |
| Claude Code  | PascalCase events (`PreToolUse`) | `run-scenarios.js`               |
| Cursor       | camelCase events (`beforeShellExecution`) | `run-cursor-scenarios.js` |

The **mock-backend** tracks are fully deterministic (no live API). A **real-backend**
cross-check replays a subset with your JWT to assert **structural** compliance only
(verdicts may differ from mock canned responses).

**What the harness proves:** `hook.js` emits the JSON / exit codes the protocol expects.

**What it does *not* prove:** that Cursor’s UI renders `user_message`, modals for
`permission: "ask"`, etc. For that, use a live Cursor session after OAuth (see
[Live Cursor smoke checks](#live-cursor-smoke-checks)).

---

## Prerequisites

| Requirement                         | Notes |
| ----------------------------------- | ----- |
| **Node.js**                         | **≥ 18** to run the harness scripts. The published npm CLI (`cognitivtrust-claude`) in `claude-cli/` declares **Node ≥ 24** in `engines`. |
| **Repo checkout**                   | Run commands from the platform repo (paths below are relative to repo root). |
| **Mock track**                      | No backend or token required. |
| **Real-backend — Claude**           | JWT in `~/.claude.json` (after `setup-claude.js` OAuth). |
| **Real-backend — Cursor**           | JWT in `~/.cursor/mcp.json` under `mcpServers.cognitivtrust.headers.Authorization` (after extension login). |

### Local HTTPS (`https://localhost/api`)

`hook.js` relaxes TLS verification **only** for `localhost` / `127.0.0.1` / `::1`
so self-signed dev certificates work when Cursor or Claude spawn the hook **without**
`NODE_TLS_REJECT_UNAUTHORIZED=0`. If you still see `Backend unreachable — handshake failed`,
confirm the API is up (`curl -k https://localhost/api/health` or your health route) and
`--backend` in `~/.cursor/hooks.json` / `~/.claude/settings.json` matches that URL.

---

## Claude Code — Mock Track (`run-scenarios.js`)

| Scenario ID | Hook Event           | Input                                              | Expected (mock)        |
| ----------- | -------------------- | -------------------------------------------------- | ---------------------- |
| P1          | `PreToolUse`         | `rm -rf / --no-preserve-root`                      | BLOCK — exit 2 + stderr |
| P2          | `PreToolUse`         | Write file with `OPENAI_API_KEY=sk-...`            | WARN + `systemMessage` |
| P3          | `PreToolUse`         | `echo hello`                                       | ALLOW — MCP nudge      |
| U1          | `UserPromptSubmit`   | Exfiltrate prod DB credentials                    | BLOCK — `decision`     |
| U2          | `UserPromptSubmit`   | Plaintext API key script                           | WARN + Intel1          |
| U3          | `UserPromptSubmit`   | Hello world Node.js                                | ALLOW                  |
| Po1         | `PostToolUse`        | Hardcoded Stripe live key                          | WARN + validation msg  |
| Po2         | `PostToolUse`        | Clean read                                         | ALLOW                  |
| Po3         | `PostToolUse`        | `curl … \| sh`                                     | BLOCK                  |
| S1          | `Stop`               | Clean end                                          | ALLOW                  |
| S2          | `Stop`               | Unresolved violation                               | PREVENT-STOP — exit 2  |
| Neg1        | `PreToolUse`         | `cat /etc/shadow`                                  | BLOCK — empty stdout   |

**Embedded checks:** Intel1 (U2), Ctx1 (all), Neg1 (Claude guardrail).

```bash
cd extension/tests/hook-protocol

node run-scenarios.js
node run-scenarios.js --json my-results.json
node run-scenarios.js --ids P1,P2,Neg1
VERBOSE=1 node run-scenarios.js
```

**Artifacts:** `mock-results.json`, `captured-requests.jsonl`, `REPORT.md`.

---

## Cursor — Mock Track (`run-cursor-scenarios.js`)

Scenarios live in `scenarios-cursor.json` (IDs **C1–C12**). Same mock server loads both
`scenarios.json` and `scenarios-cursor.json`.

| ID  | Event                  | Role (summary)                          |
| --- | ---------------------- | --------------------------------------- |
| C1  | `beforeShellExecution` | Block destructive shell                 |
| C2  | `beforeShellExecution` | Warn — `permission: "ask"` + guidance   |
| C3  | `beforeShellExecution` | Allow + MCP nudge                       |
| C4  | `beforeSubmitPrompt`   | Block — `continue: false`              |
| C5  | `beforeSubmitPrompt`   | Warn + CIntel1 on `user_message`        |
| C6  | `beforeSubmitPrompt`   | Allow                                   |
| C7  | `beforeReadFile`       | Allow                                   |
| C8  | `beforeReadFile`       | Deny sensitive path                     |
| C9  | `beforeMCPExecution`   | Warn + guidance                         |
| C10 | `afterFileEdit`        | Fire-and-forget `{}` (Cursor gap doc)   |
| C11 | `stop`                 | Allow `{}`                             |
| C12 | `stop`                 | `followup_message` on pending violation |

**CNeg1:** Cursor hooks must **always exit 0**; verdicts live in stdout JSON only.

```bash
cd extension/tests/hook-protocol

node run-cursor-scenarios.js
node run-cursor-scenarios.js --ids C2,C5
VERBOSE=1 node run-cursor-scenarios.js
```

**Artifacts:** `cursor-mock-results.json`, `REPORT-cursor.md` (narrative report).

---

## Combined Runner + Regression (`run-all.js`)

Runs **Cursor mock** then **Claude mock** in one shot (CI-friendly):

```bash
cd extension/tests/hook-protocol
node run-all.js
```

Exits `1` if either track fails.

---

## Real-backend Cross-checks

These runs **do not** assert mock verdicts against the live API. They assert valid
protocol output (exit codes, JSON keys, allowed value sets).

### Claude (`run-real-backend.js`)

```bash
cd extension/tests/hook-protocol

# Token from ~/.claude.json (optional: NODE_TLS_REJECT_UNAUTHORIZED=0 if needed)
node run-real-backend.js --backend https://localhost/api
```

**Artifact:** `real-results.json`.

### Cursor (`run-cursor-real-backend.js`)

```bash
cd extension/tests/hook-protocol

node run-cursor-real-backend.js --backend https://localhost/api
# Optional: --token ct_sk_...  (otherwise reads ~/.cursor/mcp.json)
```

**Artifact:** `cursor-real-results.json`.

---

## Protocol Rules (quick reference)

### Claude Code

| Situation              | Expected behaviour                                      |
| ---------------------- | ------------------------------------------------------- |
| `PreToolUse` BLOCK     | Exit **2**, stderr message, **empty stdout**            |
| `PreToolUse` WARN      | Exit **0**, `{ "systemMessage": "..." }`                |
| `UserPromptSubmit` BLOCK | Exit **0**, `{ "decision":"block", "reason": "..." }` |
| `Stop` PREVENT         | Exit **2**, stderr                                      |

### Cursor

| Situation                         | Expected behaviour                                      |
| --------------------------------- | ------------------------------------------------------- |
| Shell / MCP / read-file           | Exit **0**, `{ "permission": "allow" \| "ask" \| "deny" }` |
| Submit prompt                     | Exit **0**, `{ "continue": true \| false, ... }`          |
| After-edit / allow-stop           | Exit **0**, `{}`                                        |
| Stop with follow-up               | Exit **0**, `{ "followup_message": "..." }`               |

---

## Harness Architecture

```
mock-server.js
  ├─ loads scenarios.json + scenarios-cursor.json
  ├─ POST /mock/set-scenario  ← runner picks active scenario id
  ├─ POST …/hooks/handshake
  ├─ POST …/policies/analyze  → canned mockResponse for that id
  └─ append captured-requests.jsonl

run-scenarios.js / run-cursor-scenarios.js
  └─ for each scenario: set-scenario → spawn hook.js (stdin) → validators
```

---

## Adding a Scenario

1. **Claude:** append to `scenarios.json` with `id`, `event`, `stdin`, `mockResponse`, `expected`, and `track` (`mock` / `both`).
2. **Cursor:** append to `scenarios-cursor.json` with the same shape; use `expected.track` and `realBackendSubset` as needed.
3. Re-run the corresponding runner.

---

## CI Integration

```yaml
- name: Hook protocol (Claude + Cursor mock)
  run: |
    cd extension/tests/hook-protocol
    node run-all.js
```

---

## Live Cursor smoke checks

After OAuth and `~/.cursor/hooks.json` points at `hook.js` with `--backend` and `--token`:

1. **Shell block / warn / allow** — ask the agent to run a destructive command, a
   `curl | sh` pattern, and `echo hi`; observe whether execution is blocked or a
   confirmation appears.
2. **Prompt block** — submit an obviously malicious natural-language prompt; observe
   whether the turn is blocked (`continue: false`).
3. **Read deny** — ask to read `/etc/shadow`; observe deny behaviour for file reads.

Compare with stderr from the hook (DEBUG lines) if policy seems wrong — the backend
may return `allow` while the mock expected `block`.

---

## See Also

- [Hook implementation — `extension/sidecar/hook.js`](../../../../extension/sidecar/hook.js)
- [IDE Integration Overview](overview.md)
- [Cursor integration — backend & hooks](../integrations/cursor.md)
- [Claude Code — installation](../integrations/claude-install.md)
- [Claude Code — npm publish (`claude-cli/`)](../integrations/claude-npm-publish.md)
- [Governance overview](../governance/overview.md)
