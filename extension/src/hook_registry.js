/**
 * CognitivTrust — Hook Registry
 *
 * Central registry of all supported hook events for each IDE.
 * Controls which hooks are installed during configuration.
 *
 * CONFIGURABLE BY:
 *   1. Defaults below (you edit this file)
 *   2. Backend override via GET /ide/config/hooks (per-org, per-user)
 *   3. Extension setting ctrust.hookOverrides (local dev override)
 *
 * Users never see or control this — it's entirely admin/developer managed.
 */

// ── Cursor / VS Code hook events ──────────────────
// "before" hooks can block/warn. "after" hooks are informational.
// stop can inject a followup message.

const CURSOR_HOOKS = {
  // ── Existing hooks (Phase 1) ──────────────────────────────────
  beforeShellExecution: true,
  afterShellExecution: true,
  beforeMCPExecution: true,
  afterMCPExecution: true,
  beforeReadFile: true,
  afterFileEdit: true,
  beforeSubmitPrompt: true,
  stop: true,
  // ── Phase 1 Enhancement: new observability hooks ──────────────
  // Agent response / thought: capture generation_id, context_tokens, composer_mode
  afterAgentResponse: true,
  afterAgentThought: true,
  // Session lifecycle: sessionStart captures session_reason, sessionEnd captures duration
  sessionStart: true,
  sessionEnd: true,
  // Context compaction: capture context_usage_pct before truncation
  preCompact: true,
  // Subagent lifecycle: capture subagent_type, generation_id per subagent
  subagentStart: true,
  subagentStop: true,
};

// ── Claude Code hook events ───────────────────────
// PreToolUse can deny. UserPromptSubmit can block.
// PostToolUse can give feedback. Stop can prevent stopping.
// Others are for audit/observability.

const CLAUDE_HOOKS = {
  PreToolUse: true,
  PostToolUse: true,
  PostToolUseFailure: true,
  UserPromptSubmit: true,
  Stop: true,
  SessionStart: true,
  SessionEnd: true,
};

// ── Resolve enabled hooks ────────────────────────
//
// Backend response (GET /ide/config/hooks) is the source of truth.
// Local defaults above are only used when the backend is unreachable
// or returns null/undefined for that IDE type.

function resolveHooks(defaults, backendConfig) {
  if (!backendConfig || typeof backendConfig !== "object") return { ...defaults };
  const resolved = {};
  for (const key of Object.keys(defaults)) {
    resolved[key] = key in backendConfig ? !!backendConfig[key] : defaults[key];
  }
  return resolved;
}

function getEnabledCursorHooks(backendConfig) {
  const all = resolveHooks(CURSOR_HOOKS, backendConfig);
  return Object.keys(all).filter((k) => all[k]);
}

function getEnabledClaudeHooks(backendConfig) {
  const all = resolveHooks(CLAUDE_HOOKS, backendConfig);
  return Object.keys(all).filter((k) => all[k]);
}

function getAllCursorHooks() {
  return { ...CURSOR_HOOKS };
}

function getAllClaudeHooks() {
  return { ...CLAUDE_HOOKS };
}

module.exports = {
  CURSOR_HOOKS,
  CLAUDE_HOOKS,
  getEnabledCursorHooks,
  getEnabledClaudeHooks,
  getAllCursorHooks,
  getAllClaudeHooks,
  resolveHooks,
};
