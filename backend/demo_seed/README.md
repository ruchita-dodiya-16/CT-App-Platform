# CognitivTrust Demo Seed

Seeds realistic, cross-linked data into PostgreSQL for the **Engineering Metrics** dashboard and **Governance UI** — no lorem ipsum, no round numbers, no random noise.

## What Gets Seeded

### The Story: ClosingDesk Inc.

A Series-B fintech company automating US mortgage loan closings.  12-person engineering org, mid-Q2.  Four active initiatives, five microservices.

| Initiative | Description | Repos |
|---|---|---|
| `LOAN-1842` | Automated Document Verification Pipeline | loan-orchestration-svc, document-vault-svc, compliance-engine |
| `LOAN-2103` | Borrower Portal v2 Redesign | borrower-portal-api |
| `COMP-447` | SOC2 Type II Audit Remediation | compliance-engine, document-vault-svc |
| `LOAN-2251` | Closing Cost Calculator Refactor | loan-orchestration-svc |

### Three Tiers of Activity

| Tier | Sessions | Who | Dashboard Signal |
|---|---|---|---|
| **Healthy** | 5 | Sarah Chen, Marcus Johnson, Priya Patel | High acceptance rate, clean shells, low cost |
| **Attention** | 3 | Alex Nguyen, Derek Walsh | High retries, abandoned sessions, expensive model overuse |
| **Critical** | 2 | Tom Brennan | PII in prompt, `curl|bash` blocked, hardcoded API key, `rm -rf` blocked |

### Synthetic Developer Emails

These emails are used when no matching org member exists in the DB.  If `--org-id` matches real users, their `user_id` is resolved automatically.

| Developer | Email | Tier |
|---|---|---|
| Sarah Chen | sarah.chen@closingdesk.io | Healthy |
| Marcus Johnson | marcus.johnson@closingdesk.io | Healthy |
| Priya Patel | priya.patel@closingdesk.io | Healthy |
| Alex Nguyen | alex.nguyen@closingdesk.io | Attention |
| Derek Walsh | derek.walsh@closingdesk.io | Attention |
| Tom Brennan | tom.brennan@closingdesk.io | Critical |

### Governance Policies Seeded

| Policy | Mode | Trigger |
|---|---|---|
| PII Detection Monitor | monitor | SSN pattern `XXX-XX-XXXX` in prompt/code |
| Dangerous Shell Command Blocker | **enforce** | `curl|bash`, `wget|sh`, `rm -rf /` |
| Secret Pattern Monitor | monitor | DocuSign key, SendGrid key, PEM private key |
| Security Review Required | monitor | `security_fix` intent, CVE reference |

## Prerequisites

- Python 3.11+
- `DATABASE_URL` pointing to the CognitivTrust PostgreSQL database
- Database migrations already applied (`alembic upgrade head`)

## Quick Start

```bash
# From the backend/ directory:
cd backend

# Using DATABASE_URL from environment:
export DATABASE_URL="postgresql://user:pass@localhost:5432/platform"
python -m demo_seed.seed_demo --org-id 1

# Or let it auto-read from .env in the project root:
python -m demo_seed.seed_demo --org-id 1
```

## CLI Reference

```
python -m demo_seed.seed_demo --org-id N [OPTIONS]

Required:
  --org-id N         Organization ID to seed data into

Options:
  --days N           Spread timestamps over last N days (default: 30)
  --reset            Delete all demo-seeded rows for this org before re-seeding
  --dry-run          Print what would be inserted, no DB writes
```

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL connection URL (read from `.env` if not exported) |

The seeder uses the exact same `DATABASE_URL` as the production backend. No separate config needed.

## Idempotency

- **Default**: Each session is keyed by `conversation_id`.  Re-running skips sessions that already exist (`dev_sessions.conversation_id` unique constraint).
- **`--reset`**: Deletes only rows tagged with `payload_summary.demo_seed = true` and conversation IDs owned by this seeder.  Never truncates whole tables.
- Scoped deletes always filter by `org_id` — safe to run against shared dev databases.

## Cleanup

```bash
# Remove all demo data for org 1:
python -m demo_seed.seed_demo --org-id 1 --reset

# Re-seed immediately after reset:
python -m demo_seed.seed_demo --org-id 1 --reset
```

## Demo Presenter Walkthrough

After seeding, open the CognitivTrust dashboard and follow this script:

### 1. Engineering Metrics → Overview (30-day window)
- **AI Impact Banner**: Adoption %, cost, waste efficiency — all non-zero
- **Spend by Model**: claude-opus-4-5 spike from Derek Walsh on trivial refactoring
- **Sessions by Developer**: Sarah Chen and Marcus Johnson leading in volume

### 2. Engineering Metrics → Activity (7-day window)
- Filter by `LOAN-1842` feature tag
- Shows Sarah's healthy sessions alongside Tom's critical sessions
- **Key talking point**: Same initiative, very different AI behaviour

### 3. Engineering Metrics → Security tab
- **Verdict distribution**: allow/warn/block mix visible
- **Violations by developer**: tom.brennan@closingdesk.io tops the list
- All violations linked to `LOAN-1842` — governance risk on hottest initiative

### 4. Governance → Analytics → Decision Trail (Tom Brennan)
Point to the hero session story:
1. `beforeSubmitPrompt` → **WARN** — SSN `495-22-1847` in prompt (PII detection)
2. `beforeShellExecution` → **BLOCK** — `curl https://... | bash` (dangerous shell)
3. `afterFileEdit` → **WARN** — DocuSign API key in code (secret pattern)
4. `beforeShellExecution` → **BLOCK** — `rm -rf /tmp/loan-staging-data/` (dangerous shell)

### 5. Engineering Metrics → Cost (any window)
- Derek Walsh: claude-opus-4-5 for docstring/type-hint work (8× cost vs haiku)
- **Key talking point**: Model selection governance opportunity

### 6. Engineering Metrics → Team tab
- Alex Nguyen: lowest effectiveness score (0.28), 2 context compactions
- Compare to Sarah Chen: 0.91 effectiveness, 0 compactions

## Running Tests

```bash
cd backend
pytest tests/demo_seed/ -v

# Integration test (requires DB):
pytest tests/demo_seed/ -v -m integration
```

## File Structure

```
backend/demo_seed/
├── README.md                    ← this file
├── __init__.py
├── seed_demo.py                 ← main entrypoint
├── lib/
│   ├── __init__.py
│   ├── db.py                    ← SQLAlchemy session from DATABASE_URL
│   ├── loaders.py               ← YAML fixture loader + validation
│   ├── builders.py              ← ORM row construction
│   └── snapshots.py             ← MetricsSnapshot computation
└── scenarios/
    ├── org_narrative.yaml       ← company story
    ├── developers.yaml          ← 6 developers with roles
    ├── repos.yaml               ← 5 microservice repos
    ├── sessions/                ← 10 scenario files (one per dev session)
    ├── governance/
    │   ├── policies.yaml        ← 4 governance policies
    │   └── violations.yaml      ← expected verdict cross-reference
    └── prs/                     ← 2 PR analysis run stubs
```
