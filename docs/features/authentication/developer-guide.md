---
title: Authentication — Developer Guide
tags: [authentication, oauth, jwt, rbac, sso, fastapi, unified-callback]
---

# Authentication — Developer Guide

## OAuth Flow

All three providers (Google, GitHub, Azure DevOps) share a **single registered callback URL** per provider:

```
GET {API_BASE}/v1/auth/oauth/{provider}/callback
```

Both user login and plugin OAuth connection arrive at this same endpoint. The flow is differentiated by the signed `state` JWT embedded in the redirect.

### Login Flow (step by step)

1. Frontend calls `GET /v1/auth/oauth/{provider}/login`
2. Backend encodes context into a signed `state` JWT: `{ flow: "auth", mode: "login", redirect_uri }` — signed with `JWT_SECRET`
3. Backend redirects to the provider (Google, GitHub, or Azure DevOps) with `state`
4. Provider redirects to `GET /v1/auth/oauth/{provider}/callback?code=...&state=<signed-jwt>`
5. Backend decodes `state`, confirms `flow=auth`, exchanges `code` for an access token
6. Backend calls the provider's user API to fetch email and profile
7. Backend calls `AuthService.get_or_create_user()` — upserts the user record and links the OAuth account
8. Backend issues a platform JWT and redirects to `{FRONTEND_URL}/auth?token=<jwt>`
9. Frontend stores the JWT in `localStorage` and reads it on every subsequent request

### Account Linking

Connects an additional OAuth provider to an existing user account:

1. Frontend calls `POST /v1/auth/oauth/{provider}/prepare-link` (authenticated)
2. Frontend redirects to `GET /v1/auth/oauth/{provider}/login?mode=link`
3. Backend embeds `{ flow: "auth", mode: "link", user_id }` into the signed state JWT
4. After the OAuth callback, the new provider is linked to the authenticated user

### Unified Callback Design

The `state` JWT carries all routing information, enabling one callback URL per provider rather than one per use case. This simplifies OAuth app registration and is the key design enabling both login and plugin OAuth connection to share the same route. See `backend/api/v1/routes/auth.py` for the full implementation.

---

## JWT Structure

Tokens are signed with `HS256` using `JWT_SECRET`.

```json
{
  "sub": "42",
  "email": "user@example.com",
  "user_name": "Jane Dev",
  "roles": ["Default Role"],
  "org_id": 7,
  "org_role": "admin",
  "iat": 1711900000,
  "exp": 1714492000
}
```

| Field | Description |
|-------|-------------|
| `sub` | User ID (string) |
| `email` | User email |
| `org_id` | Active organization ID (nullable — null before org is selected) |
| `org_role` | Role within that org (`owner`, `admin`, `member`, `viewer`) |
| `exp` | Expiry — default 43200 minutes (30 days), configurable via `JWT_EXPIRES_MIN` |

Tokens are stored in `localStorage` on the frontend and sent as `Authorization: Bearer <token>` on every API request.

### Login and `/me` Response Fields

Both `POST /v1/auth/login` and `GET /v1/auth/me` include a `must_change_password` boolean in the `user` object:

```json
{
  "token": "...",
  "user": {
    "id": 42,
    "email": "user@example.com",
    "must_change_password": true,
    ...
  }
}
```

The frontend `ProtectedRoute` reads this flag and redirects any route to `/change-password` until it is cleared.

---

## RBAC Model

All access control is **organization-scoped**. There are no global admin permissions in the user-facing API — only org-level roles.

### Built-in Roles

| Role | Description |
|------|-------------|
| `owner` | Full control over the organization |
| `admin` | Manage members, policies, integrations, settings |
| `member` | Use features, view policies and traces |
| `viewer` | Read-only access |

### Permission Format

Permissions are stored as JSON on `org_roles`:

```json
{
  "governance": ["read", "write", "delete"],
  "settings": ["read", "write"],
  "members": ["read", "write", "invite"],
  "integrations": ["read", "write"],
  "billing": ["read"]
}
```

### FastAPI Dependencies

| Dependency | Purpose |
|------------|---------|
| `get_current_user` | Decode JWT, return user dict with `org_id` and `org_role` |
| `get_optional_user` | Same, returns `None` if no token |
| `require_org` | Require user to have an active org context |
| `require_org_member(org_id_param)` | Require org membership (any role) |
| `require_org_role(["owner", "admin"])` | Require specific role(s) |
| `require_org_permission("governance", "write")` | Require specific permission |
| `require_org_feature("feature_key")` | Block if feature is disabled for the org |

Usage example:

```python
from api.v1.deps import require_org_permission

@router.post("/{org_id}/policies")
async def create_policy(
    org_id: int,
    ctx = Depends(require_org_permission("governance", "write"))
):
    # ctx is OrgMemberContext with: user, member, org_id, role
    ...
```

The dependency resolves the full org-member context in one database query, including custom role permissions and group memberships.

---

## IDE Nonce Verification Flow

The IDE extension uses a short-lived nonce to obtain an API key without requiring the user to paste tokens manually.

```
Extension                 Backend               Browser
    │                        │                     │
    │── generate nonce ──────▶│                     │
    │                        │ store nonce (DB)    │
    │── open browser ────────────────────────────▶│
    │                        │                     │ (OAuth login)
    │                        │◀─── complete nonce ─│
    │                        │ mark nonce resolved  │
    │◀─ poll GET /setup/poll?nonce=... ────────────│
    │   (every 2s, max 5min) │                     │
    │◀─ receive API key ─────│                     │
```

1. Extension generates a UUID nonce and stores it in `ide_setup_tokens`
2. Extension opens the browser to `{FRONTEND_URL}/ide-setup?nonce=<uuid>`
3. User logs in (if not already) and the frontend calls `POST /v1/plugins/{ide}/setup/complete` with the nonce
4. Backend marks the nonce as resolved and generates an API key in `api_tokens`
5. Extension polls `GET /v1/plugins/{ide}/setup/poll?nonce=<uuid>` until it gets the key
6. Nonces expire after 5 minutes

---

## SSO / SAML (Enterprise)

Enterprise organizations configure SAML 2.0 or OIDC via `POST /v1/organizations/{org_id}/sso`.

Configuration is stored in `org_sso_configs`. Key fields:

| Field | Description |
|-------|-------------|
| `provider` | `saml` or `oidc` |
| `entity_id` | IdP entity ID |
| `sso_url` | IdP SSO redirect URL |
| `certificate` | IdP signing certificate |
| `auto_provision` | Create accounts automatically for new SSO users |
| `default_role` | Role assigned to auto-provisioned users |

SSO login flow:
1. User hits `GET /v1/auth/sso/login/{org_slug}`
2. Backend redirects to the IdP
3. IdP posts SAML assertion to `POST /v1/auth/sso/saml/callback`
4. Backend provisions or retrieves the user, issues a JWT
5. Frontend receives the JWT via redirect and stores it

---

## Password Authentication

### Password Login

`POST /v1/auth/login` accepts email + password for accounts with `auth_provider = "password"`. Returns the same JWT response as OAuth login, plus `must_change_password`.

```bash
POST /v1/auth/login
Content-Type: application/json

{ "email": "user@example.com", "password": "secret" }
```

Passwords are hashed with bcrypt via `utils.security.hash_password` / `verify_password`.

### Forgot Password

```
POST /v1/auth/forgot-password
{ "email": "user@example.com" }
```

- Always returns `200` regardless of whether the email exists (prevents enumeration).
- Generates a 64-char URL-safe token, stores `password_reset_token` and `password_reset_expires` in the user's `profile_data` JSONB column.
- Sends a reset email via `shared.email.send_email` with the link `{FRONTEND_URL}/reset-password?token=<token>`.
- Tokens expire after **60 minutes**.

### Reset Password (unauthenticated)

```
POST /v1/auth/reset-password
{ "token": "<64-char token>", "new_password": "..." }
```

- Validates token and expiry.
- Hashes and sets the new password.
- Clears `must_change_password`, `password_reset_token`, and `password_reset_expires` from `profile_data`.
- Token is **single-use** — the `profile_data` dict is replaced with a new object on commit so SQLAlchemy detects the JSONB mutation.

### Change Password (authenticated)

```
POST /v1/auth/change-password
Authorization: Bearer <token>
{ "old_password": "...", "new_password": "..." }
```

- If `must_change_password` is `true`, `old_password` is **not required** (forced change flow).
- After a successful change, `must_change_password` is cleared.

### `must_change_password` Flag

Set to `true` by:
- `OrganizationService.create_invitation` — when an admin-generated password is created for a new invitee.
- `OrganizationService.reset_member_password` — when an admin resets a member's password.

Cleared by `POST /v1/auth/reset-password` and `POST /v1/auth/change-password`.

Stored as a column in the `users` table (migration `022_add_password_reset.py`).

---

## Relevant Source Files

| File | Purpose |
|------|---------|
| `backend/api/v1/routes/auth.py` | Login, callback, link, logout, SSO, password reset routes |
| `backend/services/auth_service.py` | `get_or_create_user`, OAuth upsert, `authenticate_password`, `get_user_by_id` |
| `backend/services/organization_service.py` | `create_invitation`, `reset_member_password` — set `must_change_password` |
| `backend/api/v1/deps.py` | FastAPI dependency functions (RBAC) |
| `backend/core/config.py` | JWT config (`JWT_SECRET`, `JWT_EXPIRES_MIN`) |
| `backend/database/models/user_models.py` | `users` model — includes `must_change_password` column |
| `backend/alembic/versions/022_add_password_reset.py` | Migration adding `must_change_password` |
| `frontend/src/auth/ProtectedRoute.jsx` | Redirects to `/change-password` when flag is set |
| `frontend/src/pages/ResetPasswordPage.jsx` | Token-based reset UI |
| `frontend/src/pages/ChangePasswordPage.jsx` | Authenticated / forced-change UI |

---

## See Also

- [Organization — RBAC permissions reference](../organization/developer-guide.md#rbac)
- [IDE Integration — nonce flow details](../ide-integration/developer-guide.md)
- [Troubleshooting — OAuth callback failures](troubleshooting.md)
