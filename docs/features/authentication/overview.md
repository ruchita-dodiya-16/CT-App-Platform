---
title: Authentication Overview
tags: [authentication, oauth, jwt, sso, security]
---

# Authentication

## What Is This Feature?

Authentication in CognitivTrust controls who can access the platform. It supports three OAuth providers for login, a nonce-based verification flow for IDE extensions, enterprise SSO (SAML/OIDC), and JWT-based session management.

## Why It Exists

The platform handles sensitive governance data and AI audit trails across organizations. Robust authentication ensures only verified users and IDE sessions can read or write that data, while SSO lets enterprise teams manage access centrally through their existing identity provider.

## Key Capabilities

| Capability | Description |
|------------|-------------|
| **OAuth Login** | Sign in with GitHub, Google, or Azure DevOps |
| **Password Login** | Email + password authentication for provisioned accounts |
| **Account Linking** | Connect multiple OAuth providers to one account |
| **JWT Sessions** | Stateless Bearer tokens with configurable expiry (default 30 days) |
| **Forgot Password** | Self-service email reset link (60-minute expiry, one-time use) |
| **Forced Password Change** | Admins can require a user to set a new password on next login |
| **Admin Password Reset** | Owners and admins can reset any member's password from Settings → Members |
| **IDE Nonce Verification** | Secure browser→extension handshake to issue API keys to IDE clients |
| **Enterprise SSO** | SAML 2.0 and OIDC integration for org-managed authentication |
| **RBAC** | Organization-scoped role-based access control on every API endpoint |

## How It Fits the Platform

```
User / IDE Extension
        │
        ▼
OAuth Provider (GitHub / Google / Azure DevOps)
        │   Authorization code exchange
        ▼
Backend API  →  issues JWT  →  stored in browser localStorage
        │                           │
        │                           ▼
        │                    All API requests
        │                    Bearer <token>
        ▼
RBAC layer  →  decode JWT  →  resolve org context + permissions
```

## See Also

- [User Guide — How to log in](user-guide.md)
- [Developer Guide — OAuth flow, JWT structure, RBAC dependencies](developer-guide.md)
- [Organization — SSO configuration](../organization/developer-guide.md#sso)
- [Troubleshooting — Auth issues](troubleshooting.md)
