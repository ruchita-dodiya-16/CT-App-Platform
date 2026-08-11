---
tags: [brain, user-guide]
---

# Context Brain — User Guide

Context Brain surfaces engineering context directly in the platform UI. Once enabled, a **Brain** section appears in the sidebar with three main areas: Changes, Graph, and Review Queue.

Brain services are internal — **no host ports are exposed**. All UI requests go through the platform nginx proxy at `/brain-api/`.

---

## Enabling the Brain sidebar

Brain features are off by default. An admin must add these to `.env` and restart the frontend:

```bash
VITE_BRAIN_ENABLED=true
VITE_BRAIN_CHANGE_VIEW=true
VITE_BRAIN_API_URL=/brain-api
```

After saving, no rebuild is needed — just:

```bash
docker compose restart frontend
```

For the backend to start sending events to Brain:

```bash
# In .env
BRAIN_INGEST_ENABLED=true
BRAIN_INGEST_URL=http://brain-api:8080
BRAIN_INGEST_SHARED_SECRET_CURRENT=<same value as BRAIN_JWT_SECRET in .env.brain>
```

Then restart backend services:

```bash
docker compose up -d backend celery-worker celery-beat
```

---

## Changes

**URL:** `/app/brain/changes`

The Changes list shows all tracked engineering changes with their readiness band:

| Band | Meaning |
|---|---|
| 🟢 Green | All atoms linked, no unresolved threats, governance passed |
| 🟡 Yellow | Some atoms missing or confidence below threshold |
| 🔴 Red | Unresolved CVEs, governance block, or incomplete review chain |

The readiness band is computed by `readiness_scorer` in real time as atoms and edges are added by the linkers.

### Viewing a single change

Click any change to open the detail view at `/app/brain/changes/:id`.

The detail page shows:

- **Timeline** — ordered sequence of events (intent → PR → review → merge → CI → CVE)
- **Readiness tile** — numeric score (0–100) and contributing factors
- **Reviewers** — who reviewed, when, and what confidence the review atom carries
- **Linked CVEs** — any threat atoms connected to this change's files
- **Governance** — which constitution rules fired and their verdicts

### Filtering and searching

Use the search bar to filter by change ID, file path, or author. The list updates in real time.

---

## Graph

**URL:** `/app/brain/graph`

The interactive Cytoscape graph shows the Neo4j neighbourhood for the selected change. Nodes are coloured by atom type:

| Colour | Atom type |
|---|---|
| Blue | ChangeAtom |
| Orange | ThreatAtom / CVE |
| Green | ReviewAtom |
| Purple | DecisionAtom |
| Grey | IntentAtom, SlackAtom, CIAtom |

**Controls:**

- Scroll to zoom, drag to pan
- Click a node to see its full payload in the side panel
- Use the type filter toggles to hide/show atom types

---

## Review Queue

**URL:** `/app/brain/review-queue`

Atoms that fell below the confidence threshold are quarantined here for human review. The active-learning sampler (`brain-learning-worker`) enqueues mid-confidence atoms every 15 minutes. As an admin you can:

- **Accept** — promotes the atom to the graph with adjusted confidence
- **Reject** — discards the atom and logs the decision to the audit chain
- **Flag** — marks the atom for further investigation

Accepting or rejecting an atom is logged as a `DecisionAtom` linked to the original, providing a full audit trail. These decisions feed the weekly calibration loop to improve future confidence scores.

---

## Admin — Connectors

**URL:** `/app/brain/admin/connectors`

Upload a generic-connector YAML configuration to ingest data from external systems not covered by the built-in extractors.

Workflow:

1. Upload a YAML connector definition
2. Click **Dry Run** — Brain validates the connector and shows sample atoms it would create
3. Click **Promote** — activates the connector for live polling ingestion

!!! note "Webhook path not yet mounted"
    The per-connector webhook endpoint (`/v1/brain/ingest/{config_id}`) is implemented but not mounted on brain-api in V1. Generic connectors currently use the polling path only.

---

## API testing (developers)

All Brain API endpoints require a JWT. Mint a dev token:

```bash
JWT=$(make brain-jwt)
```

All endpoints are available through the nginx proxy. The proxy serves HTTP on port 80 (development / IP mode) or HTTPS on port 443 (domain mode).

### Health (no auth required)

```bash
# Liveness
curl -s http://localhost/brain-api/health | jq .
# Expected: {"status": "ok", "version": "..."}

# Readiness (checks Neo4j, Redis, Redpanda)
curl -s http://localhost/brain-api/ready | jq .
# Expected: {"status": "ok", "checks": {"neo4j": "ok", "redis": "ok", "redpanda": "ok"}}
```

### Changes

```bash
# List changes
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/changes?limit=10" | jq .

# Single change
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/changes/chg_8a2f" | jq .

# Change timeline (assembled by brain-assembler)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/changes/chg_8a2f/timeline" | jq .

# Change graph (Neo4j neighborhood)
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/changes/chg_8a2f/graph?limit=80" | jq .
```

### Atoms

```bash
# Write an atom (test ingestion → Redpanda → Neo4j)
curl -sX POST http://localhost/brain-api/v1/atoms \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{
    "org_id": 1,
    "type": "intent",
    "source_system": "manual",
    "detection_method": "human",
    "confidence": 1.0,
    "payload": {"task": "test"}
  }' | jq .

# List atoms by type
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/atoms?type=intent&limit=5" | jq .
```

### Context assembly

```bash
# PR review bundle
curl -sX POST http://localhost/brain-api/v1/context \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"strategy":"pr_review","org_id":1,"inputs":{"change_id":"chg_8a2f"}}' | jq .

# IDE guidance
curl -sX POST http://localhost/brain-api/v1/context \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"strategy":"ide_guidance","org_id":1,"inputs":{"files":["backend/api/v1/routes/auth.py"]}}' | jq .
```

### Natural-language query

```bash
curl -sX POST http://localhost/brain-api/v1/query \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"q":"What changed in auth.py recently?","org_id":1,"top_k":5}' | jq .
```

### Compliance

```bash
# Control coverage
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/compliance/coverage?framework=soc2" | jq .

# NL compliance question
curl -sX POST http://localhost/brain-api/v1/compliance/ask \
  -H "Authorization: Bearer $JWT" \
  -H "Content-Type: application/json" \
  -d '{"q":"Which changes touch access control?","org_id":1}' | jq .
```

### Review queue

```bash
curl -s -H "Authorization: Bearer $JWT" \
  "http://localhost/brain-api/v1/review-queue?org_id=1&status=pending&limit=10" | jq .
```

---

## Feature flags

Control Brain features per environment without redeploying:

| `.env` variable | Default | Effect |
|---|---|---|
| `VITE_BRAIN_ENABLED` | `false` | Show/hide Brain sidebar entirely |
| `VITE_BRAIN_CHANGE_VIEW` | `true` | Enable Changes list + detail pages |
| `VITE_BRAIN_VERIFY_AGENT` | `false` | Show agent-verify status on PRs |
| `BRAIN_INGEST_ENABLED` | `false` | Backend sends events to Brain via HTTP outbox |
| `BRAIN_INGEST_URL` | `http://brain-api:8080` | Internal brain-api address (container-to-container, not a host port) |
| `BRAIN_PR_ANALYSIS` | `false` | Enriches PR review with assembled brain context |
| `BRAIN_IDE_GUIDANCE` | `false` | Returns IDE guidance bundles to IDE hooks |
| `BRAIN_GOVERNANCE` | `false` | Fork-emits governance verdicts to Brain |
| `BRAIN_SLACK` | `false` | Fork-emits Slack events to Brain |
| `BRAIN_COMPLIANCE` | `false` | Enables compliance evidence collection |

After changing any `VITE_*` variable, restart the frontend:

```bash
docker compose restart frontend
```

After changing any backend `BRAIN_*` variable, restart backend services:

```bash
docker compose up -d backend celery-worker celery-beat
```
