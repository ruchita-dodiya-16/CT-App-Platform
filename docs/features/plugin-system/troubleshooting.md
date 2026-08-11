---
title: Plugin System — Troubleshooting
tags: [plugin, troubleshooting, auto-discovery, webhook, credential]
---

# Plugin System — Troubleshooting

## Plugin Not Appearing in `GET /v1/plugins`

Check these common causes:

1. **Missing `__init__.py`**: The directory `plugins/<category>/<provider>/` must have an `__init__.py`. It should re-export the plugin: `from .plugin import plugin`.

2. **No module-level `plugin` attribute**: The discovery mechanism looks for `plugin = YourPlugin()` at the module level in `plugin.py`. Other variable names are not scanned.

3. **Wrong directory structure**: The file must be at `plugins/<category>/<provider>/plugin.py`. Paths like `plugins/bitbucket/plugin.py` (missing category) are not discovered.

4. **Import error on load**: If the plugin module raises an `ImportError` (e.g. missing dependency), discovery silently skips it. Check application startup logs for import tracebacks:
   ```bash
   docker compose logs backend | grep "ImportError\|PluginRegistry"
   ```

5. **File named incorrectly**: The file must be named `plugin.py`. Files named `main.py`, `provider.py`, or anything else are not scanned.

6. **Invalid or missing `manifest.json`**: Every plugin now requires a valid `manifest.json` alongside `plugin.py`. If the manifest fails validation, the plugin is skipped. Check logs for manifest errors:
   ```bash
   docker compose logs backend | grep "Invalid manifest\|ManifestValidationError"
   ```

7. **`plugin_id` mismatch**: The `plugin_id` in `manifest.json` must exactly match the `plugin_id` class attribute in `plugin.py`. A mismatch causes the plugin to be skipped:
   ```bash
   docker compose logs backend | grep "does not match class plugin_id"
   ```

---

## Webhook Signature Verification Failing (HTTP 401)

**Cause**: The webhook secret is configured but the signature header is missing or invalid.

**GitHub**:
- Verify `GITHUB_WEBHOOK_SECRET` in `.env` matches the secret set in the GitHub webhook settings
- Check that the webhook sends the `X-Hub-Signature-256` header
- If you haven't configured a secret, leave `GITHUB_WEBHOOK_SECRET` empty — signature verification is skipped

**Other providers**:
- Check the provider's signing secret environment variable
- Verify the webhook URL is correct: `https://<api>/v1/plugins/<provider>/webhooks?org_id=<id>`

---

## Webhook Events Not Processing

**Symptom**: Webhook events appear in `webhook_events` table with `status = pending` but never move to `processed`.

**Cause**: Celery worker is not running or not consuming the `webhooks` queue.

**Fix**:
```bash
docker compose logs celery-worker | grep webhook
docker compose exec celery-worker celery -A celery_app.celery inspect ping
docker compose restart celery-worker
```

---

## Duplicate Webhooks

**Symptom**: The same event is processed multiple times.

**Cause**: The provider is sending duplicate webhook deliveries (retry on timeout).

**Fix**: The platform deduplicates webhooks by `payload_hash` within a 1-hour rolling window. If you're still seeing duplicates, check that the `payload_hash` column has the partial unique index applied:

```bash
docker compose exec backend alembic current
docker compose exec backend alembic upgrade head
```

---

## Credential Refresh Failing

**Symptom**: Connected plugins show as unhealthy after a few hours; integration checklist fails `credential_valid`.

**Cause**: The credential refresh task is not running, or the provider's refresh token has expired.

**Fix**:
1. Check Celery Beat logs: `docker compose logs celery-beat | grep maintain_plugin_credentials`
2. Reconnect the plugin manually from the Integrations page (this generates a fresh credential)
3. For OAuth providers: the refresh token itself may expire (provider-specific, usually 30–90 days). Re-authorize when prompted.

---

## Single Integration Limit Error

**Cause**: Chat and Ticket categories allow only one active integration per organization.

**Error**: `"A chat integration is already connected. Disconnect it before connecting a new one."`

**Fix**: Disconnect the existing chat or ticket integration first at **Integrations → [Provider] → Disconnect**, then connect the new one.

---

## See Also

- [Plugin System Developer Guide](developer-guide.md)
- [Background Tasks — webhook processing](../background-tasks/developer-guide.md)
- [Operations Troubleshooting](../../operations/troubleshooting.md)
