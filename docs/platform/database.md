---
title: Database Schema
tags: [database, postgresql, sqlalchemy, alembic, schema, migrations]
---

# Database Schema

**Database**: PostgreSQL 16 via CloudSQL (production) or local Docker (development)
**ORM**: SQLAlchemy 2.x
**Migrations**: Alembic

---

## Tables by Domain

### Identity & Auth

| Table | Description |
|-------|-------------|
| `users` | Core user accounts — id, email, user_name, password_hash, is_active, is_verified, must_change_password, profile_data (JSONB) |
| `auth_accounts` | OAuth provider links — provider, provider_user_id, access_token, refresh_token, scopes |

### Organizations

| Table | Description |
|-------|-------------|
| `organizations` | Tenants — name, slug, display_name, logo_url, status, subscription_tier, features JSON |
| `org_members` | User ↔ org membership — role, is_active, joined_at |
| `org_roles` | Custom roles per org — name, permissions JSON, is_system |
| `org_member_custom_roles` | M2M: members ↔ custom roles (with optional scope JSON) |
| `org_groups` | Named groups within an org — name, group_type |
| `org_group_members` | M2M: users ↔ groups (with is_leader flag) |
| `org_group_roles` | M2M: groups ↔ roles |
| `org_sso_configs` | SAML/SSO settings per org — provider, entity_id, sso_url, certificate |
| `org_repositories` | Linked repositories per org |
| `org_invitations` | Pending membership invitations — email, role, token, expires_at |

### Governance

| Table | Description |
|-------|-------------|
| `governance_policies` | Policy definitions — name, rules JSON, mode, priority, is_active |
| `agent_traces` | Audit log of governance evaluations — event_type, verdict, payload, violations |
| `governance_configs` | Per-org governance settings — default_mode, fail_open, masking_enabled, admin_blocklist |

### IDE

| Table | Description |
|-------|-------------|
| `ide_sessions` | Active IDE connections — user_id, org_id, ide_type, extension_version, last_heartbeat |
| `ide_setup_tokens` | One-time nonce-based tokens for browser→extension auth handoff |

### API & Tokens

| Table | Description |
|-------|-------------|
| `api_tokens` | Long-lived API tokens — hashed token, scopes, expires_at |

### Integrations

| Table | Description |
|-------|-------------|
| `plugin_configs` | Plugin connection state per org — plugin_id, status, access_token (encrypted), provider_data (JSONB), credential_expires_at |
| `webhook_events` | Incoming webhook log — source, event_type, payload_hash, status, processed_at |
| `notification_channels` | Outbound notification targets |

#### `plugin_configs.provider_data` (JSONB)

Stores plugin-specific metadata in a generic JSONB column. Each plugin defines its own schema for the value stored here.

**GitHub** stores an array of App installations (supports multiple GitHub orgs per platform org):

```json
{
  "installations": [
    {
      "id": 1234567,
      "account_login": "acme-corp",
      "account_type": "Organization",
      "status": "active",
      "repos": ["acme-corp/api", "acme-corp/frontend"],
      "connected_at": "2026-04-01T10:00:00Z"
    },
    {
      "id": 7654321,
      "account_login": "acme-labs",
      "account_type": "Organization",
      "status": "active",
      "repos": ["acme-labs/research"],
      "connected_at": "2026-04-02T08:00:00Z"
    }
  ]
}
```

**Unique constraint**: `(org_id, plugin_id)` — one row per plugin per org. Multi-installation support is stored within the JSONB array, not as separate rows.

### Context

| Table | Description |
|-------|-------------|
| `context_events` | Raw context events from IDE/agents |
| `context_enrichments` | Enriched context data |

---

## Key Indexes

| Index | Purpose |
|-------|---------|
| `users.email` (unique) | Login lookups |
| `organizations.slug` (unique) | Org resolution by URL slug |
| `org_members(organization_id, user_id)` (unique composite) | Membership uniqueness |
| `governance_policies(org_id, is_active)` | Policy loading |
| `agent_traces(org_id, created_at)` | Time-series trace queries |
| `webhook_events(org_id, source, created_at)` | Event lookup |
| `ide_setup_tokens.nonce` (unique) | Poll lookups |
| `webhook_events(org_id, source, payload_hash)` (partial, WHERE created_at > now - 1h) | Deduplication |
| `idx_plugin_provider_data_gin` (GIN on `plugin_configs.provider_data`) | Efficient `@>` JSONB containment queries — used to find an `installation_id` within the nested installations array |

---

## `users` Column Notes

| Column | Type | Description |
|--------|------|-------------|
| `must_change_password` | `boolean` (NOT NULL, default `false`) | Set to `true` when an admin provisions or resets a password. Cleared when the user changes their own password via `/v1/auth/change-password` or `/v1/auth/reset-password`. Added in migration `022_add_password_reset`. |
| `profile_data` | `JSONB` | Flexible metadata store. Used to hold `password_reset_token` and `password_reset_expires` during an active forgot-password flow. These keys are removed (by replacing the dict object, not in-place mutation) when the reset is consumed. |

---

## Permission JSON Format

Stored in `org_roles.permissions`:

```json
{
  "governance": ["read", "write", "delete"],
  "settings": ["read", "write"],
  "members": ["read", "write", "invite"],
  "integrations": ["read", "write"],
  "billing": ["read"]
}
```

---

## Alembic Commands

```bash
# Apply all pending migrations
docker compose exec backend alembic upgrade head

# Create a new auto-generated migration
docker compose exec backend alembic revision --autogenerate -m "add new_table"

# Downgrade one step
docker compose exec backend alembic downgrade -1

# Show current revision
docker compose exec backend alembic current

# Show migration history
docker compose exec backend alembic history --verbose

# Stamp current state (use carefully — only when out of sync)
docker compose exec backend alembic stamp head
```

---

## Direct Database Access

```bash
# Via Docker
docker compose exec postgres psql -U ct_user -d cognitivtrust

# Via local psql
psql -h localhost -p 5432 -U ct_user -d cognitivtrust
```

---

## See Also

- [Platform Architecture](architecture.md)
- [Development Quick Start — running migrations](../development/quick-start.md)
- [Operations Deployment — production database](../operations/deployment.md)
