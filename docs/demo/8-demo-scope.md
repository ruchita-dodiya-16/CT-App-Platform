# CognitivTrust — Scope of the 8 Industry Demos

**Purpose:** Share the scope of the 8 working demos and map them to the two value-prop
narratives from the product brief:

- **Version 1 — Security / CISO story:** *System of record for the Agentic SDLC —
  every AI-generated change is verifiable, safe to ship, and audit-ready.*
- **Version 2 — Engineering / CTO story:** *Trust infrastructure for agentic software
  development — continuous context, verification, and control from prompt to production,
  independent of any agent vendor.*

All 8 demos run on the **same platform and same data foundation**. The difference is the
buyer narrative we walk through, not separate products. Each company is fully **data-isolated**
— an org only ever sees its own repos, changes, evidence, and graph.

> Note: data volumes below are demo-scale (curated for clarity in a live walkthrough),
> not production load. Every number is real data currently live in the demo environment.

---

## 1. What is consistent across all 8 demos

Each of the 8 companies has, end-to-end and connected:

- **Scoped GitHub repos** (only that company's repos are visible).
- **Connected plugins** — GitHub, Slack, Notion, Linear, Atlassian Forge (Jira +
  Confluence), and an IDE surface (Cursor / Claude Code).
- **Brain → Changes:** AI/software changes in flight with readiness score, status,
  risks, decisions, owner, and "why blocked".
- **Brain → Graph:** an evidence chain per change linking
  `change → agent → ticket → policy → governance trace → verification → decision →
  risk/review → knowledge/runbook`.
- **Compliance:** SOC 2 control mapping with live coverage and zero stale evidence gaps.
- **Dashboard / activity, tickets, docs, and Slack context** scoped to the company.

Every demo shows the same core narrative beat: a **healthy governed change** (ready/deployed),
a **change in review** (warn), and a **blocked risky change** with a machine-readable reason
(missing approval, rollback plan, and data scope).

---

## 2. The two narratives these demos map to

| | Version 1 — Security / CISO | Version 2 — Engineering / CTO |
|---|---|---|
| **Value prop** | AI SDLC governance | Trust infrastructure |
| **Core question answered** | "How do you govern what AI writes?" | "Is AI making us ship faster *and* safer?" |
| **Pillars that land** | Verifiable, Audit-ready | Safe to ship, Context, Attribution, Vendor-independence |
| **What we open on screen** | Blocked change → why → evidence graph → SOC 2 coverage | Readiness across changes → evidence graph → cross-agent context |
| **Best lead demos** | Fintech, Healthcare, Insurance, Government | SaaS, Ecommerce, Media, Manufacturing |

---

## 3. The 8 demos at a glance

| # | Company | Industry | Primary narrative | Compliance focus |
|---|---------|----------|-------------------|------------------|
| 1 | ClosingDesk Inc. | Financial Services / Fintech | **V1 (Security)** | SOC 2 + PCI, lending/payments audit risk |
| 2 | CareBridge Health | Healthcare / Healthtech | **V1 (Security)** | HIPAA, PHI exposure |
| 3 | CartPilot Commerce | Ecommerce / Retail | **V2 (Engineering)** + PCI | PCI, customer data at scale |
| 4 | NimbleOps Cloud | Enterprise SaaS / Cloud | **V2 (Engineering)** | SOC 2 Type II, customer security reviews |
| 5 | HarborShield Insurance | Insurance / Insurtech | **V1 (Security)** | State regs, actuarial model governance, PII |
| 6 | CivicFlow Public Services | Government / Public Sector | **V1 (Security)** | Authority-to-operate, boundary/IaC controls |
| 7 | ForgeLine Manufacturing | Manufacturing / Industrial | **V2 (Engineering)** | OT/edge safety, supplier/supply-chain risk |
| 8 | SignalWave Media | Media / Telecom | **V2 (Engineering)** | Content/IP provenance, subscriber privacy |

---

## 4. Per-demo scope (real data currently live)

### 1. ClosingDesk Inc. — Fintech — *Version 1 (Security)*
- **5 governed changes** across 5 fintech repos.
- Hero blocked change: **COMP-447 — compliance-engine** (readiness 24, 5 risks,
  missing: approval, rollback plan, data scope).
- Healthy contrast: **LOAN-2251 — borrower-portal-api** (deployed, readiness 96, 0 risks).
- In review: **LOAN-2103 — document-vault-svc** (68, 2 risks).
- **SOC 2: 70.6% coverage, 0 open gaps**, 17 controls. Graph: 41 nodes / 60 edges.
- **Story:** highest-stakes audit environment — AI change to a compliance engine is
  blocked before it ships, with full provenance and SOC 2 evidence already collected.

### 2. CareBridge Health — Healthcare — *Version 1 (Security)*
- 3 governed changes across PHI / clinical repos.
- Hero blocked: **SEC-044 — patient-mobile-bff** (readiness 24, 5 risks).
- Healthy: **HIP-128 — clinical-workflow-api** (approved, 91). In review: **CARE-211 — phi-consent-service** (68).
- SOC 2 mapping, 0 open gaps. Graph: 44 nodes / 54 edges.
- **Story:** AI change touching patient data is gated before exposure — highest breach
  consequence, governed with evidence.

### 3. CartPilot Commerce — Ecommerce — *Version 2 (Engineering) + PCI*
- 3 governed changes across checkout / fulfillment / promo repos.
- Hero blocked: **PCI-077 — fulfillment-ops** (readiness 24, 5 risks).
- Healthy: **PAY-312 — checkout-api** (approved, 91). In review: **OPS-159 — promo-engine** (68).
- 0 open gaps. Graph: 44 nodes / 54 edges.
- **Story:** high-velocity retail engineering with PCI exposure — ship fast on agents
  without losing card-data safety.

### 4. NimbleOps Cloud — Enterprise SaaS — *Version 2 (Engineering)*
- 3 governed changes across runtime / audit-pipeline / admin-console repos.
- Hero blocked: **SOC2-118 — audit-pipeline** (readiness 24, 5 risks).
- Healthy: **ENT-420 — workflow-runtime** (approved, 91). In review: **REL-205 — admin-console** (68).
- SOC 2, 0 open gaps. Graph: 53 nodes / 54 edges.
- **Story:** the CTO ROI + vendor-independence demo — readiness on every change, one
  trust layer across agents, attribution from prompt to production.

### 5. HarborShield Insurance — Insurance — *Version 1 (Security)*
- 3 governed changes across policy-admin / claims / actuarial repos.
- Hero blocked: **PII-063 — policy-admin-portal** (readiness 24, 5 risks).
- Healthy: **CLM-502 — claims-intake-api** (approved, 91). In review: **ACT-190 — actuarial-rating-engine** (68).
- 0 open gaps. Graph: 57 nodes / 54 edges.
- **Story:** PII and actuarial-model governance — risky AI change to PII surface blocked
  with explainable reasons.

### 6. CivicFlow Public Services — Government — *Version 1 (Security)*
- 3 governed changes across benefits / permit / boundary-IaC repos.
- Hero blocked: **ATO-045 — moderate-boundary-iac** (readiness 24, 5 risks).
- Healthy: **FED-221 — benefits-case-api** (approved, 91). In review: **PERM-118 — permit-workflow-service** (68).
- 0 open gaps. Graph: 58 nodes / 54 edges.
- **Story:** authority-to-operate / boundary controls — infra-as-code change to a
  security boundary is blocked pending evidence.

### 7. ForgeLine Manufacturing — Manufacturing — *Version 2 (Engineering)*
- 3 governed changes across edge-gateway / quality / supplier repos.
- Hero blocked: **OT-062 — quality-traceability-api** (readiness 24, 5 risks).
- Healthy: **IOT-330 — factory-edge-gateway** (approved, 91). In review: **SCM-144 — supplier-risk-portal** (68).
- 0 open gaps. Graph: 84 nodes / 93 edges.
- **Story:** OT/edge reliability and supplier/supply-chain risk — AI change to a quality
  traceability system gated before reaching the floor.

### 8. SignalWave Media — Media / Telecom — *Version 2 (Engineering)*
- 3 governed changes across subscriber / broadcast / ad-decisioning repos.
- Hero blocked: **REL-061 — broadcast-ops-console** (readiness 24, 5 risks).
- Healthy: **SUB-284 — subscriber-identity** (approved, 91). In review: **ADS-130 — ad-decisioning-edge** (68).
- 0 open gaps. Graph: 84 nodes / 93 edges.
- **Story:** content/operational reliability and subscriber privacy — risky AI change to
  broadcast ops blocked before air.

---

## 5. How this maps back to the product brief

- **Version 1 (Security / CISO ICP):** demos 1, 2, 5, 6 are the sharpest — Tier 1/Tier 2
  regulated industries where AI-generated code carries existential audit risk. They show
  the three pillars that land for the CISO / GRC / DevSecOps committee: **Verifiable**
  (provenance graph), **Safe to ship** (readiness + blocked change), **Audit-ready**
  (SOC 2 coverage, zero stale evidence gaps).
- **Version 2 (Engineering / CTO ICP):** demos 3, 4, 7, 8 are the sharpest — high-velocity,
  multi-agent software orgs where the pain is delivery friction and unproven AI ROI. They
  show **context as capsule**, **provenance/attribution**, **readiness evaluation**, and
  **cross-vendor independence** — the trust infrastructure story.
- The same 5 platform pillars (Context, Provenance, Readiness, Compliance verification,
  Remediation intelligence) are visible in every demo; we simply emphasize different
  pillars per persona.

---

## 6. Open questions for review

1. Do we lead with **4 industry demos per persona** (above), or pick **one flagship per
   persona** (ClosingDesk for Security, NimbleOps for CTO) and keep the rest as "also
   available by industry"?
2. Should we add an explicit **remediation walkthrough** (pillar 5) to one demo to show
   closing the loop, not just detecting the gap?
3. Any industries to **add or drop** for the target ICP (e.g., add Edtech/FERPA for the
   security ICP, or Developer-tools/infra for the CTO ICP)?
