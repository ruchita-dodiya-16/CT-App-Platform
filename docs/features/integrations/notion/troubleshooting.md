---
title: Notion — Troubleshooting
tags: [notion, troubleshooting, debug, errors, oauth, webhook, rate-limit]
description: Diagnose and fix common Notion integration problems.
---

# Notion — Troubleshooting

## Connection Issues

### OAuth Redirects to Error or Blank Page

**Check:**

1. `NOTION_OAUTH_CALLBACK_URL` must exactly match the redirect URI in your Notion integration settings.
2. `NOTION_CLIENT_ID` and `NOTION_CLIENT_SECRET` must be set correctly.

```bash
printenv | grep NOTION
```

3. The integration must be of type **Public** — Internal integrations do not support OAuth.

---

### "No pages were shared" After OAuth Completes

**Symptoms:** Connection appears successful (green dot) but AI agents cannot find any pages.

**Cause:** The user clicked **Allow access** without selecting any pages to share in the Notion OAuth screen.

**Fix:**

1. Go to any Notion page you want CognitivTrust to access.
2. Click **Share** (top right) → **Invite** → search for the integration name → **Invite**.
3. Repeat for all target pages/databases.

No reconnect required — sharing pages is instant.

---

### Integration Cannot Access a Specific Page

**Symptoms:** AI search returns nothing for a page you know exists.

**Cause:** The page has not been shared with the CognitivTrust integration.

**Fix:** Open the page → **Share** → **Invite** → select CognitivTrust → **Full access**.

!!! tip "Share a parent page to grant access to all children"
    Sharing a top-level page automatically shares all pages nested under it. Create a `CognitivTrust` root page and nest all relevant content under it.

---

## Rate Limit Errors

### `429 Too Many Requests` from Notion

**Symptoms:** AI agent actions fail intermittently with rate limit errors, especially during bulk operations.

**Cause:** Notion's 3 req/s limit was exceeded.

**Fix:**

1. CognitivTrust automatically queues requests via the token bucket limiter. If you see these errors, it means a background job is already saturating the limit.
2. Check if a bulk import or sync job is running:

```bash
celery -A backend.celery_app inspect active -Q default
```

3. Cancel or pause the bulk job and wait for it to finish before triggering additional operations.
4. The token bucket recovers automatically — normal operations resume within seconds.

---

## Webhook Issues

### Notion Events Not Reaching CognitivTrust

!!! note "Webhooks are in beta"
    Notion webhooks have lower reliability guarantees than other integrations. This is expected.

**Diagnose:**

1. Check **Notion Integration Settings → Webhooks** — confirm the webhook is enabled and the URL is correct.
2. Check backend logs:

```bash
grep "notion.*webhook" /var/log/cognitivtrust/api.log | tail -30
```

3. Check Celery workers:

```bash
celery -A backend.celery_app inspect active -Q webhooks
```

**Fix:** If webhook delivery is unreliable, rely on on-demand API calls (search, get page) rather than webhook-triggered updates for critical workflows.

---

### "Webhook signature invalid" in Logs

**Cause:** The `webhook_secret` stored in `provider_data` does not match what Notion is using to sign payloads. This can happen if the webhook was re-created in Notion's settings after the initial connection.

**Fix:**

1. In **Notion Integration Settings → Webhooks**, copy the current signing secret.
2. Update `provider_data.webhook_secret` via the admin API (or contact your platform admin).
3. Alternatively, disconnect and reconnect to regenerate webhook configuration.

---

## Page & Content Errors

### `404 Not Found` for Pages

**Cause:** The page ID does not exist, or the page has not been shared with the CognitivTrust integration.

**Fix:**

1. Verify the page ID from the Notion URL (the alphanumeric string after the last dash in the URL).
2. Confirm the page is shared with the integration (see [Integration Cannot Access a Specific Page](#integration-cannot-access-a-specific-page)).

---

### `409 Conflict` When Updating Page Properties

**Cause:** A concurrent update modified the page between your fetch and update call.

**Fix:** Retry the operation. CognitivTrust will re-fetch the current state before retrying.

---

### Page Created but Content Looks Wrong

**Cause:** The Notion block format used for the created page may not match what you expected. Notion's API only supports a subset of block types.

**Diagnostic:** Check what was sent:

```bash
grep "notion.*create_page.*blocks" /var/log/cognitivtrust/api.log | tail -5
```

**Fix:** Ensure content blocks use supported types: `paragraph`, `heading_1`, `heading_2`, `heading_3`, `bulleted_list_item`, `numbered_list_item`, `code`, `callout`, `divider`. Unsupported block types are silently dropped by the Notion API.

---

### Database Query Returns No Results

**Cause:** The filter object passed to `query_database` does not match the database schema, or the database has no rows matching the filter.

**Fix:**

1. Confirm the database ID is correct (from the Notion URL).
2. Confirm the database is shared with the CognitivTrust integration.
3. Test the filter in Notion directly — add a filtered view matching your filter to verify rows exist.
4. Check the filter syntax matches the [Notion filter DSL](https://developers.notion.com/reference/post-database-query-filter).

---

## Token / Credential Issues

### Integration Shows Disconnected After Previously Working

**Cause:** The Notion access token was revoked. This happens when:

- The user revokes CognitivTrust in **Notion Settings → Connections**.
- The integration was deleted and re-created in Notion.

**Fix:** The Org Admin must reconnect from **Settings → Integrations → Notion → Connect**.

---

### "Token invalid" or `401 Unauthorized` in Logs

**Cause:** Same as above — token revoked.

**Verify:**

```bash
curl -H "Authorization: Bearer <stored-access-token>" \
  -H "Notion-Version: 2022-06-28" \
  "https://api.notion.com/v1/users/me"
```

If the response is `401`, the token is revoked — reconnect required.

---

## Advanced Diagnostics

### Plugin health check

```bash
curl -H "Authorization: Bearer <admin-token>" \
  https://api.yourdomain.com/v1/plugins/notion/checklist
```

### View plugin config

```sql
SELECT provider_data, credential_type, connected_at, last_health_check_at
FROM plugin_configs
WHERE plugin_id = 'notion' AND org_id = '<your-org-id>';
```

### Test a page fetch directly

```bash
curl -H "Authorization: Bearer <stored-access-token>" \
  -H "Notion-Version: 2022-06-28" \
  "https://api.notion.com/v1/pages/<page-id>"
```

---

## See Also

- [Overview & Features](overview.md)
- [User Guide](user-guide.md)
- [Setup Guide](setup.md)
- [Limitations](limitations.md)
