# Atlassian (Jira + Confluence) — Troubleshooting

---

## Forge Mode Issues

### FIT Verification Fails

**Symptom**: Webhook events from Forge are rejected with `fit_invalid`.

**Causes and fixes**:

1. **Signing secret mismatch** — `FORGE_REMOTE_SIGNING_SECRET` in your `.env` does not match the secret configured in the Forge Developer Console.
   - Verify both values are identical (no extra whitespace, no truncation)
   - Regenerate: `openssl rand -hex 32` → update both locations → restart backend

2. **Clock skew** — The server clock is more than 30 seconds out of sync.
   - Sync the server clock: `ntpdate -u pool.ntp.org` or use a system NTP daemon

3. **Forge not reaching backend** — Forge cannot deliver events to your remote URL.
   - Run `forge logs` to see delivery attempts
   - Verify `remotes[0].baseUrl` in `manifest.yml` points to a reachable HTTPS URL
   - Check that `permissions.external.fetch.backend` includes your URL

---

### Token Cache Empty

**Symptom**: API calls fail with "no token available" even though the connection is active.

**Cause**: The `appSystemToken` cache is in-memory and clears on server restart.

**Fix**:
- The cache auto-populates on the next inbound Forge event
- Trigger the hourly heartbeat manually: visit your Atlassian site (any action triggers a Forge event)
- Alternatively, wait up to 1 hour for the scheduled heartbeat trigger

---

### Pending Installation Not Appearing

**Symptom**: After installing the Forge app on Atlassian, the pending installation does not appear in CognitivTrust.

**Checks**:
1. Verify the lifecycle webhook was received:
   ```
   grep "lifecycle" /var/log/ct-backend/app.log
   # or check your log aggregation system
   ```
2. Ensure the backend was reachable when the installation occurred
3. Check `forge logs` — look for delivery attempts to your remote
4. Re-trigger: uninstall and reinstall the Forge app

---

### Bot User Has No Permissions in Jira

**Symptom**: Creating tickets fails with `403 Forbidden`.

**Fix**:
1. In Jira, go to **Project Settings** → **People** for each project
2. Search for the Forge app bot user (display name: "CognitivTrust" or your app name)
3. Assign **Developer** or **Service Account** role

---

### Bot User Has No Permissions in Confluence

**Symptom**: Creating or reading pages fails with `403 Forbidden`.

**Fix**:
1. In Confluence, go to **Space Settings** → **Permissions** for each space
2. Under **Apps**, find the Forge app
3. Grant **Read** and **Write** permissions

---

## OAuth Mode Issues

### OAuth Callback Fails

**Symptom**: After clicking "Connect via OAuth", the redirect back to CognitivTrust shows an error.

**Checks**:
1. Verify `ATLASSIAN_OAUTH_CALLBACK_URL` exactly matches the redirect URI registered in the Atlassian OAuth app
2. Check `ATLASSIAN_CLIENT_ID` and `ATLASSIAN_CLIENT_SECRET` are set correctly
3. Ensure the OAuth app has `offline_access` scope enabled (required for refresh tokens)

---

### Token Expired

**Symptom**: API calls fail after some time with `401 Unauthorized`.

**Fix**:
- OAuth tokens should refresh automatically using the stored refresh token
- If refresh fails (e.g. refresh token revoked), disconnect and reconnect
- Check that `offline_access` scope was included during OAuth connection

---

## Data Center (PAT) Issues

### PAT Validation Fails During Connect

**Symptom**: `"PAT validation failed: HTTP 401"` when connecting.

**Fixes**:
- Verify the PAT has not expired (Data Center PATs can have expiry dates)
- Confirm the `instance_url` is correct and reachable from the backend (no firewall blocks)
- Test manually: `curl -H "Authorization: Bearer <PAT>" https://jira.company.com/rest/api/2/myself`

---

### SSL Certificate Error

**Symptom**: Cannot connect to Data Center instance with SSL error.

**Fix**:
- Self-signed certificates: configure the backend's trusted certificate store
- Or use `instance_url` with `http://` (not recommended for production)

---

## General Issues

### Internal Plugins Not Connected

**Symptom**: Jira ticket creation fails even though the main Atlassian connection shows "Connected".

**Cause**: The internal `atlassian_forge_jira` and `atlassian_forge_confluence` rows in `plugin_configs` may be missing.

**Fix**: Disconnect and reconnect the Atlassian integration — this re-runs `_sync_internal_plugins`.

---

### Health Check Shows Unhealthy

**Symptom**: The health check endpoint returns `{"healthy": false}`.

**Debugging**:
1. Note the `reason` field in the response
2. `not_connected` — the plugin row is missing or status is not "connected"
3. `no_installation_id` — Forge mode row missing `forge_installation_id`
4. `token_cache_empty` — normal after restart; resolves automatically
5. `api_error` — the Atlassian API returned an error; check credentials

---

### Connection Shows as Connected But Events Not Received

**Symptom**: The connection is "Connected" but no Jira/Confluence events are processed.

**Checks**:
1. Verify the Forge app is still installed on the Atlassian site: `forge list`
2. Run `forge logs` to see if Forge is attempting event delivery
3. Check backend logs for `POST /v1/plugins/atlassian_forge/webhooks`
4. Verify `manifest.yml` uses `modules.trigger` with AVI events and string `endpoint` keys (see [Architecture](architecture.md))
5. After scope or egress changes, run `forge install --upgrade` on each site

---

## Deploy / Lint Issues

### `forge deploy` fails on lint

The manifest must use the **Forge Remote** schema: `endpoint` on triggers is a **string key** referencing a `modules.endpoint` entry, not an inline `{ remote, path }` object. Events must be AVI strings (for example `avi:jira:created:issue`), not `{ type: ... }` objects.

```bash
cd backend/plugins/platform/atlassian_forge/app
nvm use
forge lint
```

### "Not eligible for Runs on Atlassian"

Informational only. Remote apps that egress to your backend are excluded from the Runs on Atlassian program. Deploy and install still work.

### New scopes after deploy

When deploy prints *"Run forge install --upgrade"*:

```bash
forge install --upgrade --site yourdomain.atlassian.net --product jira
forge install --upgrade --site yourdomain.atlassian.net --product confluence
```

---

## Debug Commands

```bash
cd backend/plugins/platform/atlassian_forge/app
nvm use

forge list
forge logs --tail 50
forge lint
forge deploy -e development

# After manifest scope/egress changes
forge install --upgrade --site yourdomain.atlassian.net --product jira
```

Manual webhook tests (FIT required in production — use test fixtures in `backend/tests/fixtures/forge_payloads.py` for local dev):

```bash
# Legacy test header still accepted by the backend
curl -X POST https://api.yourdomain.com/v1/plugins/atlassian_forge/webhooks \
  -H "Content-Type: application/json" \
  -H "x-forge-event-type: heartbeat" \
  -d '{}'
```

Production Forge deliveries send `payload.eventType` (AVI) and `Authorization: Bearer <FIT>` instead of custom `x-forge-event-type` headers.
