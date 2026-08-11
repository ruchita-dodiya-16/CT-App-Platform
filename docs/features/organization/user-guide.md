---
title: Organization — User Guide
tags: [organization, members, roles, groups, sso, settings, invite]
---

# Organization — User Guide

## Creating an Organization

After signing in for the first time:

1. Click **Create Organization** on the dashboard
2. Enter:
   - **Name** — your organization's full name (e.g. "Acme Corporation")
   - **Slug** — a URL-friendly identifier (lowercase, hyphens only, e.g. `acme-corp`)
3. Click **Create**

You become the **Owner** of the organization with full administrative access.

---

## Subscription Tiers

| Feature | Free | Starter | Professional | Enterprise |
|---------|------|---------|--------------|------------|
| Max Members | 5 | 25 | 100 | Unlimited |
| Max Repositories | 10 | 50 | 200 | Unlimited |
| Max Groups | 3 | 10 | 50 | Unlimited |
| Custom Roles | ❌ | 5 | 20 | Unlimited |
| SSO | ❌ | ❌ | ✅ | ✅ |
| API Rate Limit | 100/min | 500/min | 2000/min | 10000/min |

To upgrade, contact sales or use the billing settings.

---

## Inviting Members

1. Navigate to **Settings → Members**
2. Click **Invite Member**
3. Enter the member's email address
4. Select a role (Admin, Manager, Developer, Member, Viewer, or Guest)
5. Click **Send Invitation**

After inviting:
- An **Invitation Created** modal appears with the generated password and the invite link — copy both for the new member.
- The invitation is listed in the **Pending Invitations** table at the bottom of the Members page.

The invited user receives an email. On first login they are redirected to the **Change Password** page and must set their own password before proceeding.

> **Seat limits**: If your organization has configured a `Max Developer Seats` (or similar per-role limit) in **Settings → General → Access Control**, inviting a member when that role is at capacity returns a `400` error. Adjust the limit or remove existing members of that role.

> **Email domain restriction**: If your organization has configured **Allowed Email Domains**, the invited email must match one of those domains. Invitations to other domains are rejected.

### Built-in Roles

| Role | Description |
|------|-------------|
| **Owner** | Full control — can delete the org, transfer ownership |
| **Admin** | Manage members, roles, integrations, governance settings |
| **Manager** | Manage groups, invite members, manage projects |
| **Member** | Standard access — use repositories, run assessments |
| **Viewer** | Read-only access across the org |
| **Guest** | Limited external access — specific resources only |

---

## Pending Invitations

The **Settings → Members** page includes a **Pending Invitations** table showing all invitations that have not yet been accepted. For each pending invitation you can:

- **Copy Link** — copies the invitation URL to your clipboard for manual delivery.
- **Cancel** — permanently revokes the invitation. The link will no longer work.

Invitations expire after **7 days** if not accepted.

> **Invitation link behaviour for existing or direct-add members**: When an admin invites an existing user or uses the *Invite with Password* flow, the user is added to the organisation immediately and the invitation is marked accepted automatically. If they visit the invitation link, they will see **"Already a Member — Go to Dashboard"** rather than an error, and a button to navigate directly to the dashboard or log in.

---

## Managing Members

### Changing a Member's Role

1. Go to **Settings → Members**
2. Click the member's name
3. Select a new role from the **Role** dropdown
4. Click **Save**

### Admin Password Reset

If a member is locked out or needs their password reset:

1. Go to **Settings → Members**
2. Find the member's row and click **Reset Password**
3. A new temporary password is generated — copy it and share it with the member securely
4. The member will be forced to change this password on their next login

### Removing a Member

1. Go to **Settings → Members**
2. Click the member's name
3. Click **Remove Member**
4. Confirm

> **Note**: You cannot remove the Owner. Transfer ownership first.

---

## Groups

Groups let you organize members into teams or departments. Roles assigned to a group are inherited by all members of that group.

### Creating a Group

1. Go to **Settings → Groups**
2. Click **Create Group**
3. Enter a name and optional description
4. Select a group type: Team, Department, Project, or Custom
5. Click **Create**

### Adding Members to a Group

1. Open the group from **Settings → Groups**
2. Click **Add Members**
3. Select members to add
4. Optionally mark a member as **Group Leader**
5. Click **Save**

### Assigning Roles to a Group

All group members inherit the assigned role:

1. Open the group
2. Click **Assign Role**
3. Select the role
4. Click **Save**

---

## Custom Roles

Admins with `roles:write` permission can create custom roles with precisely defined permissions.

1. Go to **Settings → Roles**
2. Click **Create Role**
3. Enter a name and description
4. Select permissions by resource and action
5. Click **Create**

Custom roles can be assigned to individual members or to groups.

---

## SSO Configuration

SSO requires Professional or Enterprise tier.

### Supported Providers

- **SAML 2.0** — Okta, Azure AD, OneLogin, any SAML 2.0 IdP
- **OIDC** — any OpenID Connect provider
- **OAuth 2.0** — generic OAuth providers

### Setting Up SSO

1. Navigate to **Settings → SSO**
2. Click **Configure SSO**
3. Select your provider type (SAML or OIDC)
4. Enter your IdP configuration:
   - **SAML**: Entity ID, SSO URL, IdP certificate
   - **OIDC**: Issuer, Client ID, Client Secret
5. Configure options:
   - **Domain whitelist** — email domains allowed via SSO
   - **Auto-provision** — automatically create accounts for new SSO users
   - **Default role** — role assigned to auto-provisioned users
6. Click **Save**

### Testing SSO

After configuration:

1. Copy your SSO login URL: `https://app.cognitivtrust.com/sso/<your-org-slug>`
2. Open it in a new private/incognito window
3. You should be redirected to your IdP login page
4. After login, you should arrive at the CognitivTrust dashboard

### SSO Endpoints

| Endpoint | Description |
|----------|-------------|
| `/v1/auth/sso/login/{org_slug}` | Initiate SSO login |
| `/v1/auth/sso/saml/callback` | SAML assertion callback |
| `/v1/auth/sso/oidc/callback` | OIDC authorization callback |
| `/v1/auth/sso/{org_slug}/metadata` | Download SP metadata (for SAML IdP configuration) |

---

## Organization Settings

Navigate to **Settings → General** to configure:

| Setting | Description |
|---------|-------------|
| **Allow member override** | Let members customize notification preferences |
| **Default member role** | Role assigned to members who join without an explicit role |
| **Require 2FA** | Enforce two-factor authentication for all members |
| **Notification defaults** | Default channels and conditions for alerts |

### Access Control

The **Access Control** section in **Settings → General** lets you restrict who can be invited:

| Setting | Description |
|---------|-------------|
| **Allowed Email Domains** | Comma-separated list of domains (e.g. `acme.com, contractor.io`). Only users with a matching email can be invited. Leave blank to allow all domains. |
| **Max Developer Seats** | Maximum number of members with the Developer role. Invitations that would exceed this limit are rejected with a `400` error. Set to `0` or leave blank for unlimited. |

Save your changes by clicking **Save Settings**.

---

## Best Practices

- **Start with built-in roles** before creating custom ones
- **Use groups** for team-based access control rather than assigning roles individually
- **Set up SSO first** for large organizations — then invite members in batches
- **Audit member roles regularly** — use **Settings → Members** to review who has what access
- **Document custom roles** — add clear descriptions when creating them

---

## Troubleshooting

**"Member limit reached"**: Upgrade your subscription tier, or remove inactive members.

**"Seat limit reached for this role"**: Your organization has a configured `Max … Seats` for that role. Increase the limit in **Settings → General → Access Control** or choose a different role.

**"Email domain not allowed"**: The invitee's email domain is not in the **Allowed Email Domains** list. Either add the domain in **Settings → General → Access Control** or invite a user with an allowed domain.

**"SSO not available in this tier"**: SSO requires Professional or higher. Contact your admin or sales.

**"Cannot remove owner"**: Transfer ownership to another member first at **Settings → Members**.

**"Permission denied"**: Verify your role has the required permission at **Settings → Roles**.

---

## See Also

- [Organization Overview](overview.md)
- [Organization API](api.md)
- [Authentication — SSO login flow](../authentication/user-guide.md#enterprise-sso-login)
- [RBAC — permission model](developer-guide.md#rbac-model)
