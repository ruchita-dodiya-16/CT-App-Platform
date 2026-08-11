---
title: Integrations — Troubleshooting
tags: [integrations, troubleshooting, github, slack, azure-devops, jira, webhook]
---

# Integrations — Troubleshooting

!!! info "Scope"
    This page covers **VCS and Chat integration issues**: GitHub App, Azure DevOps, Slack, and OAuth.
    For **IDE extension and hook issues** (Cursor, VS Code, Claude Code), see [IDE Integration Troubleshooting](../ide-integration/troubleshooting.md).

## OAuth Authorization Fails (Login)

**Symptoms**: Browser shows an error after authorization, or returns to the app with an error banner.

**Common causes and fixes**:

| Provider | Common issue | Fix |
|----------|-------------|-----|
| GitHub | `redirect_uri_mismatch` | Callback URL in GitHub OAuth App must be `{API_BASE}/v1/auth/oauth/github/callback` |
| Azure DevOps | `redirect_uri_mismatch` | Callback URL in Azure DevOps app must be `{API_BASE}/v1/auth/oauth/azure_devops/callback` |
| Slack | `redirect_uri_mismatch` | Redirect URL must be `{API_BASE}/v1/auth/oauth/slack/callback` |
| All | Invalid state | `SESSION_SECRET` or `JWT_SECRET` changed — clear browser cookies and retry |

> **Note**: GitHub *integration* (org connection) does not use an OAuth App — it uses the GitHub App install flow. OAuth App errors only apply to GitHub platform *login*.

---

## GitHub App Integration Issues

**"GitHub App is not configured"**
- Ensure all four env vars are set: `GH_APP_ID`, `GH_APP_PRIVATE_KEY`, `GH_APP_WEBHOOK_SECRET`, `GH_APP_SLUG`
- Restart the backend after changing env vars

**"Installation not found" / 404**
- The App is not installed on this GitHub org. Ask the org admin to install it at `https://github.com/apps/{your-slug}`
- If recently uninstalled and reinstalled, trigger a reconnect from the UI

**"Token generation failed" / 401**
- `GH_APP_PRIVATE_KEY` is misformatted. Verify it decodes to a valid PEM private key:
  ```bash
  echo "$GH_APP_PRIVATE_KEY" | base64 -d | head -3
  # Expected output: PEM header on line 1 (e.g. -----BEGIN [RSA] PRIVATE KEY-----)
  ```

**"Webhook signature invalid"**
- `GH_APP_WEBHOOK_SECRET` does not match the secret in GitHub App settings. They must be identical.

**"Suspended installation"**
- A GitHub org admin suspended the App. They must unsuspend it at `https://github.com/settings/installations`

---

## Integration Checklist Fails

**`credential_valid: fail`** (non-GitHub):
- The stored OAuth token is invalid or expired. Disconnect and reconnect to get a fresh token.

**`credential_valid: fail`** (GitHub):
- GitHub App installation token generation failed. Check `GH_APP_PRIVATE_KEY` and `GH_APP_ID`.

**`webhook_configured: warn`** (Azure DevOps, Slack):
- No webhook subscription found. Use auto-registration on the setup page, or add the webhook manually.
- GitHub App webhooks are global and never show this warning.

**`can_list_repos: fail`** (GitHub):
- The App installation may not have access to the expected repositories. Check repo permissions on the App installation in GitHub settings.

**`can_list_repos: fail`** (Azure DevOps):
- The OAuth token may lack repo access — reauthorize and grant repository permissions.

---

## Webhooks Not Arriving

**GitHub App** — Global delivery to `POST /v1/plugins/github/webhooks`:
1. Verify `GH_APP_WEBHOOK_SECRET` matches the secret in GitHub App settings
2. Verify the backend is reachable from the internet (use ngrok for local development)
3. Check delivery logs in **GitHub App settings → Advanced → Recent Deliveries**

**Other providers** (Azure DevOps, Slack):
1. Verify the webhook URL matches: `https://<api>/v1/plugins/<provider>/webhooks?org_id=<id>`
2. Check that the webhook secret matches the environment variable
3. Verify the backend is reachable from the internet
4. Check the provider's webhook delivery logs for failures

---

## Events Not Processing After Delivery

**Symptom**: Webhooks arrive (HTTP 200 response) but no processing occurs.

**Cause**: Celery worker is not running or the `webhooks` queue is backed up.

```bash
docker compose logs celery-worker | tail -50
docker compose exec celery-worker celery -A celery_app.celery inspect active
```

---

## Slack Test Notification Not Received

1. Verify the notification channel is set in **Settings → Integrations → Slack → Manage → Notification Channel**
2. Verify the bot is a member of the channel — for private channels run `/invite @CognitivTrust` inside the channel; for public channels `chat:write.public` lets the bot post without joining
3. Check that `chat:write` and `chat:write.public` scopes are granted in Slack Developer Console → **OAuth & Permissions**
4. Test the send path directly:
   ```bash
   curl -X POST http://localhost/api/v1/plugins/slack/send-notification \
     -H "Authorization: Bearer <jwt>" \
     -H "Content-Type: application/json" \
     -d '{"text": "smoke test"}'
   ```
5. Check backend logs: `docker compose logs backend | grep -i slack | tail -30`

For PR analysis notifications specifically (not just test messages), also verify the Celery `analysis` queue is healthy and Phase 3 is completing. See the [full Slack troubleshooting guide](slack-troubleshooting.md).

---

## "Single Integration Limit" Error

**Error**: "A chat integration is already connected."

**Fix**: Disconnect the existing chat integration (Slack) before connecting a different one. Navigate to **Integrations → Slack → Disconnect**.

---

## Plugin OAuth Returns 403 for Org Owners

**Symptoms**: `GET /api/v1/plugins/linear/oauth/install`, `azure_devops/oauth/install`, or `atlassian_forge/oauth/install` returns HTTP 403 "Only org admins can connect this integration" even when logged in as an org owner.

**Root cause (fixed in v4.0.1+)**: The admin RBAC check in the plugin OAuth route used the wrong JWT user dict key (`role`) instead of the correct key (`org_role`). This caused the role lookup to always fall back to `"member"`.

**Fix**: This is resolved in v4.0.1. If you are on an older version, update to the latest backend.

---

## Notion OAuth Returns 500 Internal Server Error

**Symptoms**: `GET /api/v1/plugins/notion/oauth/install` returns HTTP 500.

**Root cause (fixed in v4.0.1+)**: The generic OAuth install route passed an `org_id` keyword argument to `NotionPlugin.get_oauth_install_url()`, which does not accept that parameter. This caused a `TypeError` that surfaced as a 500.

**Fix**: This is resolved in v4.0.1. Also ensure `NOTION_CLIENT_ID` and `NOTION_CLIENT_SECRET` are set in `.env` — the OAuth URL generation will silently produce an invalid URL if these are empty.

---

## MCP Endpoint Returns 404

**Symptoms**: Cursor or Claude Code MCP connections fail; `GET/POST https://<host>/mcp` returns 404.

**Common causes and fixes**:

| Cause | Fix |
|-------|-----|
| Request is going to the **API host** (`/api/...`) | The MCP gateway is a separate service. Use `MCP_GATEWAY_URL`, not `API_BASE`. |
| Using **IP/path mode** with trailing slash: `/mcp/` | Fixed in v4.0.1 — the proxy rewrite now preserves the `/mcp` prefix. Update the proxy container. |
| `mcp-gateway` container is not running | Run `docker compose ps mcp-gateway`; if not running, check `docker compose logs mcp-gateway`. |
| IDE plugin is using `{API_BASE}/mcp` as the MCP URL | Use the URL returned by `GET /api/v1/governance/ide-config` — it now returns the correct `MCP_GATEWAY_URL`. |

**Correct MCP URLs by deployment mode**:

| Mode | MCP URL |
|------|---------|
| IP mode (local/VM, no domain) | `https://<host>/mcp` (via proxy path rewrite) |
| Domain mode (`DOMAIN_MCP` set) | `https://mcp.<yourdomain>/mcp` |
| Direct (internal testing only) | `http://mcp-gateway:7001/mcp` |

---

## See Also

- [GitHub developer setup](github.md)
- [Azure DevOps developer setup](azure-devops.md)
- [Slack developer setup](slack.md)
- [Slack App setup walkthrough](slack-setup.md)
- [Slack troubleshooting (detailed)](slack-troubleshooting.md)
- [Plugin System Troubleshooting](../plugin-system/troubleshooting.md)
- [Operations Troubleshooting](../../operations/troubleshooting.md)
