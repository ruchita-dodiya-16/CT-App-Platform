---
title: Organization — API Reference
tags: [organization, api, rest, members, roles, groups, sso, settings]
---

# Organization — API Reference

Base path: `/v1/organizations/`

All endpoints require a valid JWT. Write operations require appropriate role or permission.

---

## Organizations

| Method | Endpoint | Description | Permission |
|--------|----------|-------------|-----------|
| POST | `/organizations` | Create organization | Authenticated user |
| GET | `/v1/organizations` | List current user's organizations | Any member |
| GET | `/v1/organizations/{id}` | Get organization details | `organization:read` |
| PATCH | `/v1/organizations/{id}` | Update organization | `organization:write` |
| DELETE | `/v1/organizations/{id}` | Archive organization | `organization:delete` (owner only) |

### Create Organization

```http
POST /organizations
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "Acme Corporation",
  "slug": "acme-corp",
  "display_name": "Acme Corp",
  "description": "Enterprise security platform",
  "subscription_tier": "professional"
}
```

---

## Members

| Method | Endpoint | Description | Permission |
|--------|----------|-------------|-----------|
| GET | `/v1/organizations/{id}/members` | List members | `members:read` |
| POST | `/v1/organizations/{id}/members/invite` | Invite member | `members:invite` |
| POST | `/v1/organizations/invitations/{token}/accept` | Accept invitation | Authenticated |
| PATCH | `/v1/organizations/{id}/members/{user_id}` | Update member / reset password | `members:write` |
| DELETE | `/v1/organizations/{id}/members/{user_id}` | Remove member | `members:delete` |
| GET | `/v1/organizations/{id}/invitations` | List pending invitations | owner or admin |
| DELETE | `/v1/organizations/{id}/invitations/{invitation_id}` | Cancel invitation | owner or admin |
| GET | `/v1/invitations/{token}` | View invitation details (public) | None |

### View Invitation Details

```http
GET /v1/invitations/{token}
```

Public endpoint — no authentication required. Returns invitation metadata plus `is_accepted` and `is_expired` flags so the frontend can render the appropriate state without making a second request.

**Response (200):**

```json
{
  "invitation": {
    "id": 17,
    "email": "user@example.com",
    "role": "developer",
    "expires_at": "2026-06-01T10:00:00Z",
    "created_at": "2026-05-12T10:00:00Z",
    "accepted_at": null,
    "is_expired": false,
    "is_accepted": false
  },
  "organization": {
    "id": 1,
    "name": "acme",
    "display_name": "Acme Corp",
    "slug": "acme"
  }
}
```

> **Note:** The endpoint always returns `200` — even for accepted or expired invitations. Clients should check `is_accepted` / `is_expired` to decide what to render (e.g. "Already a Member → Go to Dashboard" instead of a generic error).

### Invite Member

```http
POST /v1/organizations/{id}/members/invite
Authorization: Bearer <token>
Content-Type: application/json

{
  "email": "user@example.com",
  "role": "developer"
}
```

**Validation checks (returns `400` on failure):**
- Role's seat limit reached (`org.settings.max_{role}_seats` exceeded)
- Email domain not in `org.settings.allowed_email_domains` (when the list is non-empty)

**Response (201):**

```json
{
  "invitation_id": 17,
  "token": "abc123...",
  "generated_password": "Xk9mP2..."
}
```

`generated_password` is only present for password-authenticated invitations and is returned **once** — it is never stored in plaintext.

### List Pending Invitations

```http
GET /v1/organizations/{id}/invitations
Authorization: Bearer <token>
```

Returns invitations with `status = "pending"` that have not yet expired.

```json
[
  {
    "id": 17,
    "email": "newdev@acme.com",
    "role": "developer",
    "token": "abc123...",
    "expires_at": "2026-05-19T10:00:00Z",
    "invited_by": { "id": 1, "email": "admin@acme.com" }
  }
]
```

### Cancel Invitation

```http
DELETE /v1/organizations/{id}/invitations/{invitation_id}
Authorization: Bearer <token>
```

Returns `200` with `{ "message": "Invitation cancelled" }`. The invitation row is hard-deleted; the accept link is immediately invalidated.

### Update Member / Admin Password Reset

```http
PATCH /v1/organizations/{id}/members/{user_id}
Authorization: Bearer <token>
Content-Type: application/json

{
  "role": "member",
  "is_active": true,
  "password": "Xk9mP2!rQz7#",
  "group_ids": [3, 7],
  "use_groups": true
}
```

All fields are optional. When `password` is included the backend sets the new hash, sets `must_change_password = true`, and the user is redirected to the Change Password page on next login. The admin is responsible for relaying the temporary password to the member (it is returned once in the UI).

---

## Groups

| Method | Endpoint | Description | Permission |
|--------|----------|-------------|-----------|
| GET | `/v1/organizations/{id}/groups` | List groups | `members:read` |
| POST | `/v1/organizations/{id}/groups` | Create group | `members:write` |
| POST | `/v1/organizations/{id}/groups/{gid}/members` | Add member to group | `members:write` |
| DELETE | `/v1/organizations/{id}/groups/{gid}/members/{uid}` | Remove from group | `members:write` |
| POST | `/v1/organizations/{id}/groups/{gid}/roles` | Assign role to group | `roles:write` |

### Create Group

```http
POST /v1/organizations/{id}/groups
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "security-team",
  "display_name": "Security Team",
  "description": "Core security engineering team",
  "group_type": "team"
}
```

**Group types**: `team`, `department`, `project`, `custom`

---

## Roles

| Method | Endpoint | Description | Permission |
|--------|----------|-------------|-----------|
| GET | `/v1/organizations/{id}/roles` | List roles | `roles:read` |
| POST | `/v1/organizations/{id}/roles` | Create custom role | `roles:write` |
| PATCH | `/v1/organizations/{id}/roles/{role_id}` | Update role | `roles:write` |
| DELETE | `/v1/organizations/{id}/roles/{role_id}` | Delete role | `roles:delete` |
| POST | `/v1/organizations/{id}/members/{mid}/roles` | Assign role to member | `roles:write` |
| DELETE | `/v1/organizations/{id}/members/{mid}/roles/{role_id}` | Remove role from member | `roles:write` |
| GET | `/v1/organizations/{id}/members/{uid}/permissions` | Get effective permissions | `members:read` |

### Create Custom Role

```http
POST /v1/organizations/{id}/roles
Authorization: Bearer <token>
Content-Type: application/json

{
  "name": "security-analyst",
  "display_name": "Security Analyst",
  "description": "Can run assessments and view reports",
  "permissions": {
    "repositories": ["read"],
    "governance": ["read", "analyze"],
    "audit": ["read"]
  },
  "priority": 25
}
```

---

## Settings

| Method | Endpoint | Description | Permission |
|--------|----------|-------------|-----------|
| GET | `/v1/organizations/{id}/settings` | Get settings | `settings:read` |
| PATCH | `/v1/organizations/{id}/settings` | Update settings | `settings:write` |
| GET | `/v1/organizations/{id}/settings/effective` | Get merged settings (org + member overrides) | `settings:read` |

### Update Settings

```http
PATCH /v1/organizations/{id}/settings
Authorization: Bearer <token>
Content-Type: application/json

{
  "settings": {
    "allow_member_override": true,
    "default_member_role": "member",
    "require_2fa": false,
    "notification_defaults": {
      "email_on_assessment_complete": true,
      "slack_on_critical_findings": true
    },
    "allowed_email_domains": ["acme.com", "contractor.io"],
    "max_developer_seats": 10
  }
}
```

**Access control settings** (stored in `org.settings` JSONB):

| Key | Type | Description |
|-----|------|-------------|
| `allowed_email_domains` | `string[]` | Domains permitted for invitations. Empty list = no restriction. |
| `max_{role}_seats` | `integer` | Maximum members allowed with that role (e.g. `max_developer_seats`). `0` or absent = unlimited. |

---

## SSO

| Method | Endpoint | Description | Permission |
|--------|----------|-------------|-----------|
| GET | `/v1/organizations/{id}/sso` | Get SSO config | `sso:read` |
| POST | `/v1/organizations/{id}/sso` | Create/update SSO config | `sso:write` |
| DELETE | `/v1/organizations/{id}/sso` | Remove SSO config | `sso:write` |

### Configure SAML SSO

```http
POST /v1/organizations/{id}/sso
Authorization: Bearer <token>
Content-Type: application/json

{
  "provider": "saml",
  "config": {
    "idp_entity_id": "https://idp.example.com/saml",
    "idp_sso_url": "https://idp.example.com/saml/sso",
    "idp_certificate": "-----BEGIN CERTIFICATE-----\n...\n-----END CERTIFICATE-----",
    "attribute_mapping": {
      "email": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/emailaddress",
      "name": "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"
    }
  },
  "domain_whitelist": ["acme.com"],
  "auto_provision": true,
  "default_role": "member"
}
```

---

## See Also

- [Organization User Guide](user-guide.md)
- [Organization Developer Guide](developer-guide.md)
- [Authentication — SSO flow](../authentication/developer-guide.md#sso--saml-enterprise)
