---
title: Authentication — Troubleshooting
tags: [authentication, troubleshooting, oauth, jwt, sso, debug]
---

# Authentication — Troubleshooting

## OAuth Login Fails with `redirect_uri_mismatch`

**Cause**: The redirect URI registered in the OAuth provider app doesn't match `API_BASE`.

**Fix**:
- Verify `API_BASE` in `.env` matches the **public URL** used to reach the backend:
  - Local dev: `http://localhost/api` (via nginx proxy)
  - Local dev (ngrok): `https://<subdomain>.ngrok.io`
  - IP deployment: `https://<your-ip>/api`
  - Domain deployment: `https://api.yourdomain.com`
- In the provider's developer console, set the redirect URI to:
  ```
  {API_BASE}/v1/auth/oauth/{provider}/callback
  ```
- The backend reads both `API_BASE_URL` and `API_BASE` (in that order) when building callback URLs.

---

## `Invalid OAuth state` Error After Login

**Cause**: The signed `state` JWT could not be verified.

**Fix**:
- Check that `SESSION_SECRET` has not changed between the login initiation and the callback. If it changed, existing in-progress sessions are invalidated.
- Clear your browser cookies and retry.
- Verify the `JWT_SECRET` is stable across deployments (no random regeneration on each start).

---

## Login Window Doesn't Open (IDE Extension)

**Cause**: The extension cannot open the browser, or the browser is blocked.

**Fix**:
- Check your default browser settings.
- Ensure your firewall allows outbound HTTPS to your CognitivTrust backend.
- Try running the login command again: **CognitivTrust: Log In** from the command palette.

---

## Extension Shows Warning / Expired Session

**Cause**: The API key has expired or the backend is unreachable.

**Fix**:
- Run **CognitivTrust: Log In** to re-authenticate.
- For Cursor/VS Code, API keys auto-refresh every 5 minutes — a warning means the last refresh failed.
- Check that the backend is reachable: `curl {BACKEND_URL}/health` should return `{"ok": true}`.

---

## SSO Not Available

**Cause**: SSO requires Professional or Enterprise tier.

**Fix**:
- Upgrade your organization's subscription. Contact `enterprise@cognitivtrust.com`.

---

## SSO Login Fails with `User Not Provisioned`

**Cause**: `auto_provision` is disabled and no account exists for this SSO user.

**Fix**:
- Enable `auto_provision` in your SSO config: `POST /v1/organizations/{org_id}/sso` with `"auto_provision": true`.
- Or manually create the user first, then they can use SSO.

---

## Cannot Remove Organization Owner

**Cause**: Every organization must have exactly one owner.

**Fix**:
- Transfer ownership to another member first: `PATCH /v1/organizations/{org_id}/members/{user_id}` with `"role": "owner"`.
- Then remove the original owner.

---

## Debug Routes (Local Dev Only)

The `AUTH_DEBUG_TEST.md` content is available for Azure OAuth local debugging. Key routes:

```bash
# Test token generation
GET /v1/auth/test-token?email=user@example.com

# Check current user from token
GET /v1/auth/me
Authorization: Bearer <token>

# Check SSO status for an org
GET /v1/auth/sso/status/{org_slug}
```

These debug routes are only available when `DEBUG=true` is set in the environment. Never enable in production.

---

## See Also

- [Authentication Developer Guide](developer-guide.md)
- [Organization — SSO configuration](../organization/user-guide.md#sso-configuration)
- [Operations Troubleshooting](../../operations/troubleshooting.md)
