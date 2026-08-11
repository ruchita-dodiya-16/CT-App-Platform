---
title: Organization — Developer Guide
tags: [organization, rbac, permissions, roles, groups, sso, database, fastapi]
---

# Organization — Developer Guide

## Data Model

```
Organization
├── Members (users with org-specific roles)
│   ├── Owner (1 per org)
│   ├── Admins
│   ├── Managers / Members / Viewers / Guests
│   └── Custom role assignments
├── Groups (teams / departments / projects)
│   └── Group members (with optional leader flag)
├── Custom Roles
│   └── Permission JSON (resource → actions[])
├── Permission Groups (system + custom)
├── SSO Config
├── Repositories
└── Settings
```

### Database Tables

| Table | Description |
|-------|-------------|
| `organizations` | Tenants — name, slug, display_name, status, subscription_tier, features JSON |
| `org_members` | User ↔ org membership — role (built-in), is_active, joined_at |
| `org_roles` | Custom roles per org — name, permissions JSON, is_system |
| `org_member_custom_roles` | M2M: members ↔ custom roles (with optional scope) |
| `org_groups` | Named groups within an org — name, group_type |
| `org_group_members` | M2M: users ↔ groups (with is_leader flag) |
| `org_group_roles` | M2M: groups ↔ roles |
| `org_sso_configs` | SAML/OIDC settings — provider, entity_id, sso_url, certificate |
| `org_invitations` | Pending invitations — email, role, token, expires_at |

---

## RBAC Model

### Permission Format

Permissions are stored as JSON on `org_roles.permissions`:

```json
{
  "governance": ["read", "write", "delete"],
  "settings": ["read", "write"],
  "members": ["read", "write", "invite"],
  "integrations": ["read", "write"],
  "billing": ["read"]
}
```

The format is `resource:action`. For example, `governance:write` grants the ability to create and update governance policies.

### Full Permission Matrix

| Resource | Actions | Description |
|----------|---------|-------------|
| `organization` | read, write, manage, delete | Organization-level management |
| `members` | read, write, invite, delete | Team member management |
| `roles` | read, write, delete | Role and permission group management |
| `projects` | read, write, delete | Multi-repo project containers |
| `repositories` | read, write, onboard, delete | Code repository access |
| `governance` | read, write, delete, analyze | Policies, hooks, telemetry |
| `plugins` | read, write, admin, connect, disconnect | Plugin management |
| `plugins:webhooks` | receive | Inbound webhook processing |
| `plugins:notifications` | send | Send notifications via chat |
| `plugins:tickets` | write | Create tickets via integrations |
| `ide` | read, write, configure | IDE extension setup and config |
| `settings` | read, write | Organization settings |
| `billing` | read, write | Billing and subscriptions |
| `sso` | read, write | SSO configuration |
| `audit` | read, export | Audit logs |
| `api_keys` | read, write, delete | API key management |

### Default Role Permissions

| Role | Key Permissions |
|------|-----------------|
| **Owner** | All permissions on all resources |
| **Admin** | Everything except `organization:delete` |
| **Manager** | Org read, members manage, projects, repos, governance, plugins |
| **Developer** | Org read, projects rw, repos rw, governance analyze, IDE |
| **Viewer** | Read-only across org, members, projects, repos, governance |
| **Guest** | `organization:read`, `projects:read` only |

### System Permission Groups

Pre-defined bundles seeded into every organization at creation:

| Group | Purpose |
|-------|---------|
| Governance Admin | Full governance access |
| Plugin Manager | Connect and manage all plugins |
| Project Lead | Manage projects and repositories |
| IDE User | Use IDE extensions and analyze code |
| Billing Admin | Manage billing and subscriptions |
| Auditor | Read audit logs and governance traces |
| Notifier | Send notifications and create tickets |

System groups are **immutable** — they cannot be modified or deleted via the API.

### Custom Permission Groups

Users with `roles:write` can create custom groups:

```bash
POST /v1/organizations/{org_id}/permission-groups
Content-Type: application/json

{
  "name": "security_reviewer",
  "display_name": "Security Reviewer",
  "permissions": [
    ["governance", "read"],
    ["governance", "analyze"],
    ["audit", "read"]
  ]
}
```

---

## FastAPI Permission Enforcement

All permission checks use the dependency functions in `api/v1/deps.py`:

```python
from api.v1.deps import require_org_permission, require_org_role

# Require specific permission
@router.post("/{org_id}/policies")
async def create_policy(
    org_id: int,
    ctx = Depends(require_org_permission("governance", "write"))
):
    # ctx: OrgMemberContext { user, member, org_id, role, permissions }
    ...

# Require specific role(s)
@router.delete("/{org_id}")
async def delete_org(
    org_id: int,
    ctx = Depends(require_org_role(["owner"]))
):
    ...
```

The `OrgMemberContext` resolves permissions from:
1. The member's built-in role default permissions
2. Custom role assignments (direct or via groups)
3. Permission group memberships

Resolution is a union — any matching permission grants access.

---

## Adding a New Permission

1. Add the resource and actions to `PERMISSION_CATEGORIES` in `core/rbac_permissions.py`
2. Update `DEFAULT_ORG_ROLES` to include the new permissions for relevant built-in roles
3. Update `frontend/src/constants/permissions.js` to match
4. Create an Alembic migration if DB-level enforcement is needed

---

## SSO Implementation

SSO configuration is stored in `org_sso_configs`. The auth service reads this when processing `GET /v1/auth/sso/login/{org_slug}`.

### SAML Flow

1. `GET /v1/auth/sso/login/{org_slug}` — backend loads SSO config, builds SAML AuthnRequest, redirects to IdP
2. IdP authenticates user, posts SAML assertion to `POST /v1/auth/sso/saml/callback`
3. Backend verifies assertion signature using `idp_certificate`
4. Backend extracts email from assertion, applying `attribute_mapping`
5. If `auto_provision=true` and user doesn't exist: create user, assign `default_role`
6. Backend issues JWT, redirects to `{FRONTEND_URL}/auth?token=<jwt>`

### SP Metadata

The service provider metadata (for configuring your IdP) is served at:
```
GET /v1/auth/sso/{org_slug}/metadata
```

---

## Slug Requirements

- Lowercase letters, numbers, and hyphens only
- 2–100 characters
- Globally unique across all organizations
- Used in URLs: `/v1/organizations/<slug>/...`
- Cannot be changed after creation (it is the org's stable identifier)

---

## Subscription Tier Enforcement

Tier limits are checked in the service layer, not the API layer. Key limits:

```python
TIER_LIMITS = {
    "free":         { "max_members": 5, "max_repos": 10, "max_groups": 3, "sso": False },
    "starter":      { "max_members": 25, "max_repos": 50, "max_groups": 10, "sso": False },
    "professional": { "max_members": 100, "max_repos": 200, "max_groups": 50, "sso": True },
    "enterprise":   { "max_members": None, "max_repos": None, "max_groups": None, "sso": True },
}
```

`None` means unlimited.

---

## Invitation Management

### List Pending Invitations

```
GET /v1/organizations/{org_id}/invitations
Authorization: Bearer <token>   # requires owner or admin
```

Returns all invitations where `status = "pending"` and `expires_at > now()`.

### Cancel an Invitation

```
DELETE /v1/organizations/{org_id}/invitations/{invitation_id}
Authorization: Bearer <token>   # requires owner or admin
```

Hard-deletes the invitation record. The invitation link will return `404` if used after cancellation.

### Invite with Generated Password

When `POST /v1/organizations/{org_id}/invite` creates a password-authenticated invitation, `OrganizationService.create_invitation` auto-generates a secure random password, hashes it, stores it on the new (or existing) user record, and sets `user.must_change_password = True`. The plain-text password is returned once in the API response and surfaced in the **Invitation Created** modal — it is never stored in plaintext.

```json
{
  "invitation_id": 17,
  "token": "abc123...",
  "generated_password": "Xk9mP2..."
}
```

### Seat Limit Enforcement

Enforcement lives inside `OrganizationService.create_invitation` (not in the route layer) so it is applied for every code path that creates an invitation.

```python
# Inside OrganizationService.create_invitation
max_seats = org.settings.get(f"max_{role.lower()}_seats")
if max_seats is not None and int(max_seats) > 0:
    current_count = db.query(OrgMember).filter(
        OrgMember.organization_id == org_id,
        OrgMember.role == role,
        OrgMember.is_active == True,
    ).count()
    if current_count >= int(max_seats):
        raise ValueError(f"Seat limit reached: maximum {max_seats} {role} seat(s) allowed")
```

The route catches `ValueError` and returns `HTTP 400`. A limit of `0` or `null` means "no limit". The UI only exposes `max_developer_seats`; limits for other roles must be set directly via the settings API.

`org.settings` is updated via `PATCH /v1/organizations/{org_id}/settings` or through **Settings → General → Access Control**.

### Email Domain Enforcement

Enforcement also lives inside `OrganizationService.create_invitation`:

```python
allowed_domains = org.settings.get("allowed_email_domains")
if allowed_domains:
    domains = [d.strip().lower() for d in str(allowed_domains).split(",") if d.strip()]
    invitee_domain = email.split("@")[-1].lower() if "@" in email else ""
    if invitee_domain not in domains:
        raise ValueError(f"Email domain '{invitee_domain}' is not allowed for this organization")
```

`allowed_email_domains` is a comma-separated string stored in `org.settings`. The route surfaces the `ValueError` as `HTTP 400`.

---

## Admin Password Reset

```
PATCH /v1/organizations/{org_id}/members/{user_id}
{ "reset_password": true }
```

Internally calls `OrganizationService.reset_member_password(session, org_id, user_id)` which:

1. Generates a new random password.
2. Hashes it and updates `user.password_hash`.
3. Sets `user.must_change_password = True`.
4. Returns the plain-text password once for the admin to relay.

---

## `UpdateMemberRequest` Schema

The `PATCH /v1/organizations/{org_id}/members/{user_id}` endpoint accepts:

```python
class UpdateMemberRequest(BaseModel):
    role: Optional[str]
    is_active: Optional[bool]
    reset_password: Optional[bool]
    group_ids: Optional[List[int]]   # assign member to these groups
    use_groups: Optional[bool]       # whether group-based role resolution is active
```

`group_ids` and `use_groups` are forwarded directly to the service layer for group membership and permission resolution. Omitting them leaves the current state unchanged.

---

## See Also

- [Organization API](api.md)
- [Authentication — JWT org_id context, must_change_password](../authentication/developer-guide.md)
- [Platform Database Schema](../../platform/database.md)
