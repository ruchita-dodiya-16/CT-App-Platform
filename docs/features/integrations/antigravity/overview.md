---
title: Antigravity IDE Integration — Overview
tags: [antigravity, ide, governance, coming-soon]
---

# Antigravity IDE Integration

> **Status**: Coming Soon — this integration is in preview. API surface may change before GA.

## Overview

The Antigravity integration connects the [Antigravity IDE](https://antigravity.ai) to CognitivTrust Platform, enabling first-class governance awareness directly inside the editor. When connected, the platform can push governance hooks, analysis results, and PR insights into the Antigravity workspace in real time.

## Capabilities

| Capability | Details |
|---|---|
| **Send instructions** | Push governance annotations and analysis results to the IDE |
| **Receive instructions** | Accept developer intents and coding context from the IDE |
| **Receive events** | React to IDE events (file edits, commits, PR creation) |

## Setup (Preview)

1. Navigate to **Settings → Integrations → Antigravity**
2. The integration is marked **Coming Soon** — sign up for early access at [antigravity.ai](https://antigravity.ai)
3. Once available:
   - Install the **CognitivTrust plugin** from the Antigravity marketplace
   - Copy the API key from the **Antigravity setup page** in CognitivTrust
   - Paste the API key into the plugin settings inside Antigravity
   - The IDE will automatically connect and start receiving governance hooks

## Environment Variables

No additional server-side environment variables are required. The integration uses API-key-based authentication managed through the plugin setup page.

## Security

| Feature | Details |
|---|---|
| **API key** | Stored Fernet-encrypted at rest in `plugin_configs.config` |
| **Transport** | All IDE ↔ platform communication uses HTTPS/TLS |

## See Also

- [Cursor IDE Integration](../cursor/overview.md)
- [Claude Code Integration](../claude-code/overview.md)
- [Integrations Overview](../overview.md)
