---
title: Organization Overview
tags: [organization, multi-tenancy, rbac, roles, groups, sso, members]
---

# Organization

## What Is This Feature?

Organizations are the top-level multi-tenancy boundary in CognitivTrust. All data — repositories, governance policies, audit traces, integrations — is scoped to an organization. Every user belongs to one or more organizations with a specific role.

## Why It Exists

Enterprise teams need isolated environments, centralized access control, and the ability to define team-specific policies. Organizations provide:

- **Data isolation** between teams and customers
- **Flexible RBAC** with built-in roles, custom roles, and permission groups
- **Group-based access** to manage permissions at team scale
- **SSO integration** to authenticate users via corporate identity providers

## Key Capabilities

| Capability | Description |
|------------|-------------|
| **Multi-tenancy** | Full data isolation per organization |
| **Built-in roles** | Owner, Admin, Manager, Member, Developer, Viewer, Guest |
| **Custom roles** | Define roles with precise `resource:action` permissions |
| **Groups** | Organize members into teams; roles assigned to groups apply to all members |
| **Invitation management** | Pending invitations table with one-click cancel and copy-link |
| **Admin password reset** | Owners/admins can reset any member's password; member is forced to change it on next login |
| **Seat limits** | Configure maximum members per role (e.g. `Max Developer Seats`) to control access |
| **Email domain enforcement** | Restrict invitations to specific email domains |
| **SSO** | SAML 2.0 and OIDC for enterprise identity providers |
| **Subscription tiers** | Free / Starter / Professional / Enterprise with different limits |

## See Also

- [User Guide — create org, invite members, configure SSO](user-guide.md)
- [Developer Guide — RBAC model, permission format, custom roles](developer-guide.md)
- [API Reference — organization endpoints](api.md)
- [Authentication — JWT org context](../authentication/developer-guide.md)
