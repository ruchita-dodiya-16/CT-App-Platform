# Brain Demo Queries — Stakeholder Wow Moments

> **Brain API**: `http://localhost:18080`
> **Neo4j Browser**: `http://localhost:7474`
> **JWT Token** (admin, org 1, 30-day expiry):
> ```
> eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJkZW1vLXVzZXIiLCJvcmdfaWQiOjEsInJvbGUiOiJhZG1pbiIsImF1ZCI6ImNvZ25pdGl2dHJ1c3QtcGxhdGZvcm0iLCJpc3MiOiJjb2duaXRpdnRydXN0LXBsYXRmb3JtIiwiaWF0IjoxNzc4ODMwMDE3LCJleHAiOjE3ODE0MjIwMTd9.6zextn18mHIM2Ye78-CAVAo7Ze6PNoDpHO-u1dpRsqg
> ```
>
> Set it as a shell variable for convenience:
> ```bash
> export BRAIN_JWT="eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJkZW1vLXVzZXIiLCJvcmdfaWQiOjEsInJvbGUiOiJhZG1pbiIsImF1ZCI6ImNvZ25pdGl2dHJ1c3QtcGxhdGZvcm0iLCJpc3MiOiJjb2duaXRpdnRydXN0LXBsYXRmb3JtIiwiaWF0IjoxNzc4ODMwMDE3LCJleHAiOjE3ODE0MjIwMTd9.6zextn18mHIM2Ye78-CAVAo7Ze6PNoDpHO-u1dpRsqg"
> export NEO4J_AUTH="neo4j:brain-neo4j-please-change"
> ```

---

## Table of Contents

1. [Graph Overview](#1-graph-overview)
2. [What decisions were made on a PR and why?](#2-what-decisions-were-made-on-a-pr-and-why)
3. [Who owns this area of code and what changes have they made?](#3-who-owns-this-area-of-code)
4. [What's the change spine for this feature?](#4-change-spine)
5. [Are there security threats linked to recent changes?](#5-security-threats)
6. [What did the team discuss in Slack about this decision?](#6-slack-discussions)
7. [What IDE prompts led to this code change?](#7-ide-prompts)
8. [Governance compliance trail for a PR](#8-governance-trail)
9. [What's the blast radius if we change this service?](#9-blast-radius)
10. [Brain API Context Strategy Calls](#10-context-strategies)

---

## 1. Graph Overview

**Business value**: Instant visibility into the entire knowledge graph — how many entities the Brain has captured across code, decisions, discussions, threats, and compliance.

### Cypher (Neo4j Browser)

```cypher
// Total node count by type
MATCH (n) RETURN labels(n) AS type, count(*) AS count ORDER BY count DESC

// Total edge count by type
MATCH ()-[r]->() RETURN type(r) AS edge_type, count(*) AS count ORDER BY count DESC LIMIT 25

// Graph density — how interconnected the knowledge is
MATCH (n:Atom) WHERE n.org_id = 1
WITH count(n) AS nodes
MATCH ()-[r]->() WITH nodes, count(r) AS edges
RETURN nodes, edges, round(toFloat(edges) / nodes, 2) AS avg_edges_per_node
```

### curl — Neo4j HTTP API

```bash
curl -s -u $NEO4J_AUTH -H "Content-Type: application/json" \
  http://localhost:7474/db/neo4j/tx/commit \
  -d '{"statements":[{"statement":"MATCH (n) RETURN labels(n) AS type, count(*) AS count ORDER BY count DESC"}]}' | python3 -m json.tool
```

---

## 2. What decisions were made on a PR and why?

**Business value**: Full decision provenance — every PR decision with rationale, author, and linked review comments. Answers audit questions like "why was this merged?" in seconds.

### Cypher (Neo4j Browser)

```cypher
// All decisions on a specific repo's PRs
MATCH (d:DecisionAtom)
WHERE d.org_id = 1
RETURN d.id, d.evidence, d.payload, d.event_time
ORDER BY d.event_time DESC LIMIT 10

// Decisions with their linked reviews and changes (full provenance chain)
MATCH (d:DecisionAtom)-[:HAS_DECISION]-(c:ChangeAtom)
WHERE d.org_id = 1
OPTIONAL MATCH (c)-[:HAS_VERIFICATION]-(v:VerificationAtom)
RETURN d.id AS decision,
       d.evidence AS title,
       c.id AS change_id,
       c.readiness_band AS readiness,
       collect(v.id) AS verifications
ORDER BY d.event_time DESC LIMIT 10

// Drill into a specific PR's decision and all associated context
MATCH (d:DecisionAtom)
WHERE d.org_id = 1 AND d.id CONTAINS 'Test-repo'
OPTIONAL MATCH (d)-[r]-(related:Atom)
RETURN d.id, d.evidence, type(r) AS relationship, labels(related) AS related_type, related.id AS related_id
```

### curl — Brain API

```bash
# List all decisions
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/decisions" | python3 -m json.tool

# Decisions for a specific repo
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/decisions?repo=jimil-ct/Test-repo" | python3 -m json.tool

# Structured query for decisions
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/query \
  -d '{"org_id":1,"mode":"structured","filter":{"type":"decision","limit":10}}' | python3 -m json.tool
```

---

## 3. Who owns this area of code and what changes have they made?

**Business value**: Instant code ownership mapping — know who to ask about any file, who has been most active, and what their recent changes look like. Critical for incident response and onboarding.

### Cypher (Neo4j Browser)

```cypher
// All known people and their linked atoms
MATCH (p:PersonAtom)
WHERE p.org_id = 1
OPTIONAL MATCH (p)<-[:OWNED_BY]-(c:ChangeAtom)
RETURN p.id AS person,
       count(c) AS changes_owned
ORDER BY changes_owned DESC

// Code atoms and their ownership chain
MATCH (code:CodeAtom)-[:DEFINES]-(fn:FunctionAtom)
WHERE code.org_id = 1
RETURN code.id AS file, collect(fn.id) AS functions
LIMIT 10

// Who touched what — cross-reference decisions, reviews, and discussions
MATCH (d:DecisionAtom)
WHERE d.org_id = 1
WITH d, d.payload AS p
RETURN p.actor AS developer,
       count(d) AS decisions_made,
       collect(DISTINCT p.repo)[..3] AS repos
ORDER BY decisions_made DESC

// Full ownership graph for a specific file path
MATCH (code:CodeAtom)
WHERE code.org_id = 1
OPTIONAL MATCH (code)-[:INCLUDES_CODE]-(change:ChangeAtom)
OPTIONAL MATCH (change)-[:OWNED_BY]-(person:PersonAtom)
RETURN code.id AS file, collect(DISTINCT person.id) AS owners, count(change) AS change_count
ORDER BY change_count DESC LIMIT 10
```

### curl — Brain API

```bash
# List all person atoms
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=person" | python3 -m json.tool

# List code atoms
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=code&limit=10" | python3 -m json.tool
```

---

## 4. What's the change spine for this feature?

**Business value**: Visualize the complete lifecycle of a change — from initial PR through code review, governance checks, Slack discussions, IDE prompts, and final verification. The "digital twin" of a software change.

### Cypher (Neo4j Browser)

```cypher
// List all changes with readiness scores
MATCH (c:ChangeAtom)
WHERE c.org_id = 1 AND c.superseded_by IS NULL
RETURN c.id AS change_id,
       c.title AS title,
       c.status AS status,
       c.readiness_band AS readiness,
       c.primary_owner AS owner,
       c.event_time AS created
ORDER BY c.event_time DESC LIMIT 20

// Full change spine — every atom linked to a specific change
MATCH (c:ChangeAtom {org_id: 1})
WHERE c.superseded_by IS NULL
MATCH (n:Atom {org_id: 1})
WHERE n.change_id = c.id AND n.id <> c.id
RETURN c.id AS change_id, c.title AS change_title,
       labels(n) AS atom_type, n.type AS type, n.id AS atom_id,
       n.event_time AS when
ORDER BY c.id, n.event_time
LIMIT 50

// Deep dive: one change with all its artifacts
MATCH (c:ChangeAtom)
WHERE c.org_id = 1 AND c.title <> '(orphan-resolved)'
WITH c LIMIT 1
OPTIONAL MATCH (c)-[r]-(n:Atom)
WHERE n.org_id = 1
RETURN c.id AS center,
       c.title AS title,
       type(r) AS relationship,
       labels(n)[-1] AS connected_type,
       n.id AS connected_id
```

### curl — Brain API

```bash
# List all changes (paginated)
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/changes" | python3 -m json.tool

# Get a specific change's full graph neighborhood
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/changes/chg_8a2f/graph" | python3 -m json.tool

# Get change timeline (assembler-powered, cached)
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/changes/chg_8a2f/timeline" | python3 -m json.tool
```

---

## 5. Are there security threats linked to recent changes?

**Business value**: Automated security intelligence — every code change is scanned for hardcoded secrets, injection patterns, weak crypto, and known CVEs. Threats are automatically linked to the changes that introduced them.

### Cypher (Neo4j Browser)

```cypher
// All threats by severity
MATCH (t:ThreatAtom)
WHERE t.org_id = 1
RETURN t.id, t.evidence, t.payload, t.source_system, t.confidence
ORDER BY t.event_time DESC LIMIT 20

// Threats linked to specific changes
MATCH (t:ThreatAtom)-[:INTRODUCES_RISK]-(c:ChangeAtom)
WHERE t.org_id = 1
RETURN c.id AS change, c.title AS change_title,
       t.id AS threat, t.evidence AS threat_detail,
       t.payload.severity AS severity,
       t.payload.cwe_id AS cwe
ORDER BY t.event_time DESC

// CWE mapping — which weakness categories appear most
MATCH (t:ThreatAtom)-[:MAPS_TO]-(cwe:CweAtom)
WHERE t.org_id = 1
RETURN cwe.id AS cwe, count(t) AS threat_count
ORDER BY threat_count DESC LIMIT 15

// Known exploited vulnerabilities linked to our dependencies
MATCH (kev:KnownExploitedAtom)-[:HAS_KEV_ENTRY]-(t:ThreatAtom)
RETURN t.id AS threat, kev.id AS kev_entry
LIMIT 10

// Compliance framework coverage
MATCH (cf:ComplianceFrameworkAtom)
OPTIONAL MATCH (cf)<-[:MAPS_TO_FRAMEWORK]-(n:Atom)
RETURN cf.id AS framework, count(n) AS mapped_atoms
ORDER BY mapped_atoms DESC
```

### curl — Brain API

```bash
# List all threats
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=threat&limit=20" | python3 -m json.tool

# Threats linked to a specific change
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/query \
  -d '{"org_id":1,"mode":"structured","filter":{"type":"threat","limit":20}}' | python3 -m json.tool
```

---

## 6. What did the team discuss in Slack about this decision?

**Business value**: Captures the "why" behind decisions that lives in Slack. LLM-enriched intent classification (bug report, review request, blocker, status update) automatically links conversations to the changes they reference.

### Cypher (Neo4j Browser)

```cypher
// All Slack discussions, most recent first
MATCH (d:DiscussionAtom)
WHERE d.org_id = 1
RETURN d.id, d.payload.channel AS channel,
       d.payload.actor AS author,
       d.payload.summary AS message,
       d.payload.intent AS intent,
       d.detection_method AS method,
       d.event_time
ORDER BY d.event_time DESC LIMIT 20

// Discussions linked to changes (via change_id or graph edges)
MATCH (disc:DiscussionAtom)
WHERE disc.org_id = 1 AND disc.change_id IS NOT NULL
OPTIONAL MATCH (c:ChangeAtom {id: disc.change_id})
RETURN disc.id AS discussion,
       disc.payload.summary AS snippet,
       disc.payload.intent AS intent,
       disc.change_id AS linked_change,
       c.title AS change_title
ORDER BY disc.event_time DESC LIMIT 15

// Discussions mentioning specific PRs (LLM-extracted references)
MATCH (d:DiscussionAtom)
WHERE d.org_id = 1 AND d.payload.extracted_refs IS NOT NULL
RETURN d.id, d.payload.summary AS message,
       d.payload.extracted_refs AS references,
       d.detection_method
ORDER BY d.event_time DESC LIMIT 10
```

### curl — Brain API

```bash
# List all discussion atoms
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=discussion&limit=15" | python3 -m json.tool

# Structured query for discussions with change_id
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/query \
  -d '{"org_id":1,"mode":"structured","filter":{"type":"discussion","source_system":"slack_extractor","limit":15}}' | python3 -m json.tool
```

---

## 7. What IDE prompts led to this code change?

**Business value**: Full AI-assisted development traceability — every IDE prompt (Cursor, Claude Code, etc.) is captured with the files it touched, linking AI suggestions to the actual code changes. Essential for AI governance and understanding how AI tools are used.

### Cypher (Neo4j Browser)

```cypher
// All IDE prompt atoms
MATCH (ide:Atom)
WHERE ide.org_id = 1 AND ide.type = 'ide_prompt'
RETURN ide.id,
       ide.payload.actor AS developer,
       ide.payload.ide_kind AS ide,
       ide.payload.prompt_text AS prompt,
       ide.payload.selected_files AS files,
       ide.change_id AS linked_change,
       ide.event_time
ORDER BY ide.event_time DESC LIMIT 15

// IDE prompts linked to a specific change
MATCH (ide:Atom)
WHERE ide.org_id = 1 AND ide.type = 'ide_prompt' AND ide.change_id IS NOT NULL
OPTIONAL MATCH (c:ChangeAtom {id: ide.change_id})
RETURN ide.payload.prompt_text AS prompt,
       ide.payload.ide_kind AS ide,
       c.title AS change_title,
       ide.event_time
ORDER BY ide.event_time DESC

// Agent atoms — AI agent actions tracked
MATCH (a:Atom)
WHERE a.org_id = 1 AND a.type = 'agent'
RETURN a.id, a.payload.agent_id AS agent,
       a.payload.kind AS kind,
       a.payload.model AS model,
       a.payload.summary AS action_summary,
       a.payload.cost_usd AS cost
ORDER BY a.event_time DESC LIMIT 10
```

### curl — Brain API

```bash
# List IDE prompt atoms
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=ide_prompt&limit=10" | python3 -m json.tool

# List agent action atoms
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=agent&limit=10" | python3 -m json.tool
```

---

## 8. Governance compliance trail for a PR

**Business value**: Tamper-evident audit trail for every governance check — which policies were evaluated, what the verdict was, and the full rationale. Satisfies SOC 2 / ISO 27001 control evidence requirements.

### Cypher (Neo4j Browser)

```cypher
// All governance trace atoms
MATCH (g:GovernanceTraceAtom)
WHERE g.org_id = 1
RETURN g.id,
       g.payload.policy_id AS policy,
       g.payload.verdict AS verdict,
       g.payload.severity AS severity,
       g.payload.actor AS actor,
       g.payload.surface AS surface,
       g.payload.summary AS summary,
       g.event_time
ORDER BY g.event_time DESC LIMIT 20

// Governance verdicts linked to changes
MATCH (g:GovernanceTraceAtom)
WHERE g.org_id = 1 AND g.change_id IS NOT NULL
OPTIONAL MATCH (c:ChangeAtom {id: g.change_id})
RETURN g.payload.verdict AS verdict,
       g.payload.policy_id AS policy,
       c.id AS change,
       c.title AS change_title,
       g.payload.summary AS rationale
ORDER BY g.event_time DESC

// Policy atoms — what rules exist
MATCH (p:PolicyAtom)
WHERE p.org_id = 1
RETURN p.id, p.payload.title AS policy_name,
       p.payload.enforcement AS enforcement,
       p.payload.summary AS description

// Governance verdicts + their cited policies
MATCH (g:GovernanceTraceAtom)-[:CITES_POLICY]-(p:PolicyAtom)
WHERE g.org_id = 1
RETURN g.id AS trace, g.payload.verdict AS verdict,
       p.id AS policy, p.payload.title AS policy_name
```

### curl — Brain API

```bash
# List governance traces
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=governance_trace&limit=15" | python3 -m json.tool

# List policies
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=policy" | python3 -m json.tool

# Raw Cypher query for governance verdicts (admin only)
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/query \
  -d '{
    "org_id": 1,
    "mode": "raw_cypher",
    "cypher": "MATCH (g:GovernanceTraceAtom) WHERE g.org_id = $org_id RETURN g.id, g.payload ORDER BY g.event_time DESC LIMIT 10"
  }' | python3 -m json.tool
```

---

## 9. What's the blast radius if we change this service?

**Business value**: Impact analysis before you ship — see every downstream dependency, who owns what, which threats exist, and what governance checks would fire. Prevents "we didn't know it would break that" moments.

### Cypher (Neo4j Browser)

```cypher
// Find a change and its full blast radius (2-hop neighborhood)
MATCH (c:ChangeAtom)
WHERE c.org_id = 1 AND c.title <> '(orphan-resolved)'
WITH c LIMIT 1
CALL {
  WITH c
  MATCH (c)-[r1]-(hop1:Atom)-[r2]-(hop2:Atom)
  WHERE hop1.org_id = 1 AND hop2.org_id = 1
  RETURN hop1, hop2, r1, r2
  LIMIT 100
}
WITH c,
     collect(DISTINCT labels(hop1)[-1]) AS first_hop_types,
     collect(DISTINCT labels(hop2)[-1]) AS second_hop_types,
     count(DISTINCT hop2) AS blast_radius
RETURN c.id AS change, c.title AS title,
       first_hop_types, second_hop_types,
       blast_radius AS total_impacted_nodes

// Dependency chain — what depends on what
MATCH (d:DependencyAtom)
WHERE d.org_id = 1
OPTIONAL MATCH (d)-[:INCLUDES_DEPENDENCY]-(code:CodeAtom)
RETURN d.id, d.payload.name AS package,
       d.payload.ecosystem AS ecosystem,
       d.payload.version AS version,
       collect(code.id) AS used_in_files
ORDER BY d.event_time DESC LIMIT 15

// Function-level impact: which functions are defined in which code
MATCH (code:CodeAtom)-[:DEFINES]-(fn:FunctionAtom)
WHERE code.org_id = 1
RETURN code.id AS file,
       collect(fn.payload.name) AS functions,
       count(fn) AS function_count
ORDER BY function_count DESC LIMIT 10

// Cross-reference: changes that share the same files
MATCH (c1:ChangeAtom)-[:INCLUDES_CODE]-(code:CodeAtom)-[:INCLUDES_CODE]-(c2:ChangeAtom)
WHERE c1.org_id = 1 AND c2.org_id = 1 AND c1.id < c2.id
RETURN c1.id AS change_a, c2.id AS change_b, code.id AS shared_file
LIMIT 20
```

### curl — Brain API (Graph endpoint)

```bash
# Full graph neighborhood of a change (nodes + edges for visualization)
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/changes/chg_8a2f/graph" | python3 -m json.tool

# Dependencies
curl -s -H "Authorization: Bearer $BRAIN_JWT" \
  "http://localhost:18080/v1/atoms?type=dependency&limit=15" | python3 -m json.tool
```

---

## 10. Brain API Context Strategy Calls

These assemble rich, multi-source context bundles by combining graph queries, embeddings, and reranking. Each strategy is optimized for a specific use case.

### PR Review Context

Assembles everything relevant for reviewing a PR: related changes, threat findings, governance verdicts, past discussions, and ownership information.

```bash
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/context \
  -d '{
    "org_id": 1,
    "strategy": "pr_review",
    "change_id": "chg_8a2f",
    "inputs": {
      "change_id": "chg_8a2f",
      "repo": "cognitivtrust/platform"
    },
    "timeout_ms": 10000
  }' | python3 -m json.tool
```

### Change View Context

Full timeline of a change — decisions, reviews, code, threats, discussions, governance, IDE prompts. Powers the Change View UI.

```bash
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/context \
  -d '{
    "org_id": 1,
    "strategy": "change_view",
    "change_id": "chg_8a2f",
    "inputs": {
      "change_id": "chg_8a2f"
    },
    "timeout_ms": 5000
  }' | python3 -m json.tool
```

### IDE Guidance Context

Returns security and compliance context for an IDE hook — helps the AI coding assistant understand what policies apply and what risks exist in the area being edited.

```bash
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/context \
  -d '{
    "org_id": 1,
    "strategy": "ide_guidance",
    "inputs": {
      "files": ["brain/api/brain_api/metrics.py"],
      "prompt_text": "Add error handling to the metrics collection endpoint"
    },
    "timeout_ms": 5000
  }' | python3 -m json.tool
```

### Slack Q&A Context

Answers questions about the codebase using knowledge from the graph — pulling in relevant changes, decisions, threats, and discussions.

```bash
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/context \
  -d '{
    "org_id": 1,
    "strategy": "slack_qa",
    "query": "What security threats have been found in the authentication service?",
    "inputs": {
      "query": "What security threats have been found in the authentication service?"
    },
    "timeout_ms": 60000
  }' | python3 -m json.tool
```

### Governance Context

Evaluates governance policies against a proposed action.

```bash
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  http://localhost:18080/v1/context \
  -d '{
    "org_id": 1,
    "strategy": "governance",
    "inputs": {
      "policy_id": "sec-001",
      "surface": "ide_hook",
      "files": ["brain/api/brain_api/metrics.py"]
    },
    "timeout_ms": 5000
  }' | python3 -m json.tool
```

### Agent Verify

Rate-limited verification endpoint — agents call this before taking actions to check if the Brain approves.

```bash
curl -s -X POST -H "Authorization: Bearer $BRAIN_JWT" \
  -H "Content-Type: application/json" \
  "http://localhost:18080/v1/changes/chg_8a2f/verify?explain=true" \
  -d '{
    "agent": {
      "id": "cursor-demo",
      "kind": "cursor",
      "version": "0.50",
      "human_in_the_loop": true
    },
    "proposed_action": {
      "kind": "code_edit",
      "summary": "Add Prometheus metrics endpoint for Brain health monitoring",
      "files": ["brain/api/brain_api/metrics.py"],
      "evidence": "Requested by team to track atom ingestion rates"
    }
  }' | python3 -m json.tool
```

---

## Quick Reference: Atom Types in the Graph

| Atom Type | Count | Source |
|-----------|-------|--------|
| KnownExploitedAtom | 1,590 | CISA KEV feed |
| ExploitabilityAtom | 1,000 | EPSS scores |
| AdversarialAiAtom | 170 | MITRE ATLAS |
| ExternalIntelAtom | 101 | NVD / OSV |
| FunctionAtom | 96 | Code extractor (AST) |
| ChangeAtom | 90 | Change correlator |
| ThreatAtom | 34 | GitHub diff scan / feeds |
| CweAtom | 32 | CWE mapping |
| ImportAtom | 31 | Code extractor |
| DependencyAtom | 30 | GitHub extractor |
| ComplianceFrameworkAtom | 27 | Framework mapper |
| CodeAtom | 25 | Code extractor |
| DiscussionAtom | 20 | Slack extractor |
| VerificationAtom | 15 | Verify endpoint |
| DecisionAtom | 14 | GitHub extractor (PRs) |
| ReviewAtom | 5 | GitHub extractor |
| GovernanceTraceAtom | 5 | Governance extractor |
| RepoAtom | 4 | Code extractor |
| PolicyAtom | 4 | Governance extractor |
| PersonAtom | 4 | Person linker |

## Quick Reference: Edge Types

| Edge Type | Count | Meaning |
|-----------|-------|---------|
| HAS_KEV_ENTRY | 71,764 | CVE → Known Exploited |
| HAS_EPSS_SCORE | 48,941 | CVE → Exploitability score |
| INCLUDES_CODE | 85 | Change → Code files |
| DEFINES | 83 | Code → Functions |
| MAPS_TO_FRAMEWORK | 79 | Threat → Compliance framework |
| IMPORTS | 39 | Code → Import |
| INTRODUCES_RISK | 37 | Change → Threat |
| INCLUDES_DEPENDENCY | 30 | Code → Dependency |
| APPLIES_TO | 29 | Policy → Code/Change |
| HAS_VERIFICATION | 15 | Change → Verification |
| OWNED_BY | 14 | Change → Person |
| MAPS_TO | 14 | Threat → CWE |
| DETECTED_IN | 12 | Threat → Code |
| HAS_DECISION | 10 | Change → Decision |
| ADDRESSES | 7 | Change → Threat fix |
| REFERENCED_BY | 6 | Discussion → Change |
| CONTAINS_FILE | 5 | Repo → Code |
| CITES_POLICY | 5 | GovernanceTrace → Policy |
| HAS_DISCUSSION | 4 | Change → Discussion |
