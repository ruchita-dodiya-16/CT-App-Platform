## Critical assets

**Purpose:** Identify what the application protects and prioritize findings based on asset sensitivity. A vulnerability affecting critical assets has higher impact than one affecting non-critical assets.

### Asset classification

**Tier 1 — Credentials and secrets (highest sensitivity):**
Authentication tokens, API keys, session identifiers, passwords, password hashes, cryptographic keys, signing secrets, encryption keys, OAuth tokens, refresh tokens, JWT secrets.

**Tier 2 — Regulated and sensitive data:**
- PII: Names, emails, phone numbers, addresses, government IDs, dates of birth, biometric data
- PHI: Medical records, diagnoses, prescriptions, lab results, insurance information
- PCI: Card numbers, CVVs, expiration dates, cardholder names, billing addresses
- Financial: Account balances, transaction histories, salary records, tax information

**Tier 3 — Access control infrastructure:**
Role definitions, permission matrices, access control lists, ownership predicates, tenant boundaries, group memberships, policy configurations.

**Tier 4 — Infrastructure credentials:**
Database connection strings, cloud IAM credentials, SSH keys, service account tokens, deployment secrets, container registry credentials, secrets manager access.

**Tier 5 — Operational and system data:**
Audit logs, security event logs, configuration stores, feature flags, rate limit configurations, AI/LLM system prompts, tool definitions, model endpoints.

### Application to findings

When evaluating a finding:
1. Identify all assets that could be affected by the vulnerability
2. Determine the highest tier among affected assets
3. Reflect asset sensitivity in `severity_raw` — vulnerabilities affecting Tier 1-2 assets should be Critical or High
4. List specific assets at risk in the finding description
5. When uncertain which assets are affected, enumerate all plausible ones and set `needs_manual_review: true`

### Asset inventory requirement

Build and maintain an explicit asset inventory in the artifact metadata:
- Assign stable `asset_id` for each critical asset
- Record `name`, `tier`, and evidence of where the asset appears
- Reuse `asset_id` in finding-level `assets_impacted` to keep traceability consistent
