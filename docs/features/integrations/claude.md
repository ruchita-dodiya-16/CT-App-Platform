---
title: Anthropic API Key — Governance AI Agent
tags: [claude, anthropic, ai-agent, governance, developer, setup]
---

# Anthropic API Key — Governance AI Agent

The platform uses the Anthropic API (Claude) as the AI reasoning engine for real-time governance evaluation of developer prompts and code.

!!! note "Looking for Claude Code setup?"
    To set up **Claude Code** with CognitivTrust security hooks and MCP, see the [Claude Code Installation Guide](claude-install.md).

---

## Environment Variable

```bash
ANTHROPIC_API_KEY=sk-ant-...
```

This key is **required** for governance policy analysis. Without it:

- `FULL_INTELLIGENCE` events fall back to blocklist-only evaluation
- The governance engine logs a warning and returns `allow` (fail-open) or `block` (fail-closed) depending on your configuration

---

## Where It Is Used

The Anthropic API is called in `backend/services/governance/` when:

- A `beforeSubmitPrompt` or `UserPromptSubmit` event arrives
- An `afterFileEdit` or `PostToolUse` event arrives
- Any event classified as `FULL_INTELLIGENCE`

The API call uses `claude-3-5-sonnet` (or configured model) with a structured prompt containing the event payload and org governance rules.

---

## Model Configuration

```bash
ANTHROPIC_MODEL=claude-3-5-sonnet-20241022
```

Defaults to Claude 3.5 Sonnet. Do not change this unless you have a specific reason — other models may produce different verdict formats.

---

## Cost Estimation

The governance dashboard shows a **COGS estimate** — an approximation of Anthropic API costs based on token counts. This is informational only.

---

## Rate Limits

Anthropic's API has rate limits. If you hit them:

1. Reduce the number of `FULL_INTELLIGENCE` events by narrowing hook configuration
2. Upgrade your Anthropic plan
3. The platform will fail-open (allow) on rate limit errors if `fail_open=true`

---

## See Also

- [Claude Code — Installation Guide](claude-install.md)
- [Claude Code CLI — Publishing to npm](claude-npm-publish.md)
- [Governance Developer Guide — AI agent evaluation](../governance/developer-guide.md)
- [IDE Integration Developer Guide](../ide-integration/developer-guide.md)
- [Plugin System — BaseIDEPlugin](../plugin-system/developer-guide.md)
