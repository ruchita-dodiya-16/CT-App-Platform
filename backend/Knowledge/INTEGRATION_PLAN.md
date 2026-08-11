# Knowledge Base Integration Plan

This document shows how the Knowledge base in this folder is wired into the existing analysis pipeline. The goal is simple: the Knowledge becomes a **context layer** for the pipeline — not just a prompt add-on. Some parts go into LLM agents as distilled instructions; other parts become deterministic Python code so the pipeline stops asking the LLM to do things the LLM is bad at (arithmetic, threshold decisions, short-circuit rules).

---

## Core idea

We treat the Knowledge base as three layers, not as "more prompt text":

1. **Instruction layer (LLM sees it).** Distilled packets — imperative rules, checklists, evidence tables — injected into sub-agent and Verification Engine prompts.
2. **Code layer (LLM never sees it).** Decision trees, weighted formulas, category-to-tag lookups implemented as Python so results are deterministic and auditable.
3. **Schema layer (both see it).** JSON schemas that the LLM must fill and Python must validate (for example, the FP justification structure from B5).

Raw `.md` files stay in this folder as human-readable source of truth, but they **never** enter a prompt directly. Every consumer reads a distilled packet from `Knowledge/distillations/` or a compiled Python constant.

All LLM stages also receive a **Universal Anti-Hallucination Preamble** (7 rules, G1-G7) before any knowledge packets. This is the single switch that most improves determinism and removes bias drift.

---

## Step 1. Runtime Configuration — no changes

File: `backend/project_analysis/agent_helpers/runtime_configuration.py`

This agent only extracts configuration (env vars, endpoints, dependencies, auth setup). It is a reader, not a judge. Injecting Knowledge here costs tokens and adds no accuracy.

**Decision:** leave as-is. No Knowledge injected.

---

## Step 2. Architecture — small, optional add

File: `backend/project_analysis/agent_helpers/architecture.py`

This agent builds the architecture diagram and identifies components. Today it does not explicitly reason about trust boundaries.

**Decision:** leave the agent's core prompt unchanged. Optionally inject a tiny slice of D2 Step 4 (trust boundaries) as a checklist so the Mermaid diagram can mark boundary edges. This is a low-risk, high-clarity add. Fully optional — the Verification Engine covers trust-boundary reasoning regardless.

If we do add it, the source is `D2_Non_STRIDE_Threat_Modeling_SOP.md` Step 4, distilled into packet `d2_step4_boundaries_arch_hint`.

---

## Step 3. Threat Modeler — supervisor + 6 sub-agents

Files:
- Supervisor: `backend/project_analysis/agent_helpers/threat_modeler.py`
- Sub-agents: `backend/project_analysis/agent_helpers/threat_modeler/*.py`

Every sub-agent receives, in order:

1. **Universal preamble** (G1-G7 grounding rules).
2. **Its own distilled packets** (listed below).
3. **No raw `.md` content.**

### Supervisor

Role: builds the manifest of what the sub-agents must cover and checks for coverage gaps.

| Packet | Source | Purpose |
|---|---|---|
| `d2_step1_system` | D2 Step 1 | System decomposition checklist for manifest enumeration |
| `d2_step3_journeys` | D2 Step 3 | User-journey framing so the supervisor maps findings against real flows |

---

### 3.1 UntrustedInputFlow

Role: trace where external input enters the system and where it flows.

| Packet | Source | Purpose |
|---|---|---|
| `d2_step4_boundaries` | D2 Step 4 | Trust-boundary taxonomy used as a navigation aid |
| `attacker_mindset` | D2 Steps 5+6 | "Think like an attacker" prompts for hypothesis generation |

No E-series catalog applies here — this agent is a tracer, not a vulnerability pattern matcher.

---

### 3.2 AuthorizationInvariant

Role: detect authorization flaws — IDOR, missing authz checks, privilege escalation.

| Packet | Source | Purpose |
|---|---|---|
| `idor_taxonomy` | E1 | Full IDOR classification (direct/indirect/nested/batch/temporal) |
| `idor_pairs` | E2/E3 | 3-5 curated vulnerable-vs-secure code pairs as few-shot exemplars |
| `d2_step2_assets` | D2 Step 2 | Critical-assets checklist so the agent knows what's worth protecting |
| `attacker_mindset` | D2 Steps 5+6 | Adversarial probing patterns |

Biggest recall gain in the whole pipeline — IDORs are highly varied and hard to catch without the taxonomy.

---

### 3.3 IntegrityBoundary

Role: detect integrity and trust-boundary violations — confused deputy, missing service auth, tampered inputs.

| Packet | Source | Purpose |
|---|---|---|
| `microservices_auth` | E6 | Inter-service authentication patterns and anti-patterns |
| `confused_deputy` | E6 | Authorization-context-loss detection |
| `mtls_patterns` | E7 | Distributed mTLS patterns |
| `input_tampering` | E4 | Client-side integrity-assumption flaws |
| `d2_step4_boundaries` | D2 Step 4 | Full trust-boundary taxonomy |
| `attacker_mindset` | D2 Steps 5+6 | Adversarial framing |

Highest concept density — touches three knowledge domains.

---

### 3.4 RuntimeExposure

Role: detect runtime exposure — exposed services, SSRF, misconfigured network-level controls.

| Packet | Source | Purpose |
|---|---|---|
| `service_mesh` | E6 | Service-mesh exposure patterns |
| `d2_step2_assets` | D2 Step 2 | Critical-assets awareness |

Narrow scope, high precision gain.

---

### 3.5 StateMachine

Role: detect business-logic flaws — race conditions, workflow bypass, state corruption.

| Packet | Source | Purpose |
|---|---|---|
| `business_logic_patterns` | E4 | Race conditions, workflow bypass, state corruption catalog |
| `business_logic_pairs` | E5 | Curated labelled vulnerable-vs-secure pairs |
| `d2_step3_journeys` | D2 Step 3 | User-journey framing to reason about legitimate vs abusive flows |
| `attacker_mindset` | D2 Steps 5+6 | Adversarial framing |

Biggest recall gain on business-logic bugs.

---

### 3.6 DangerousCapability

Role: detect high-risk capabilities — code exec, file read/write, SSRF, deserialization.

| Packet | Source | Purpose |
|---|---|---|
| `ssrf_subsection` | E6 | SSRF-specific patterns |
| `attacker_mindset` | D2 Steps 5+6 | Adversarial framing |

Minimal add — this agent is already pattern-scan driven.

---

## Step 4. Verification Engine — deep refactor

File: `backend/project_analysis/agent_helpers/verification_engine.py`

This is the arbiter, and it is where the biggest change happens. Today the VE prompt hand-codes B1/B2/B4/C1 inline and asks the LLM to do arithmetic and pick severity labels.

The VE now runs in **two halves inside the same stage**:

- **4.A LLM layer** — the model reads distilled packets and emits structured evidence + attribute scores, nothing more.

A finding is considered "verified" only after both halves run. There is no separate post-process step.

### 4.A Verification Engine — LLM layer


#### VE packets (12 total)

| Packet | Source |
|---|---|
| `triage_classification_definitions` | B1 |
| `fp_signal_patterns` | B4 Step 1 |
| `reachability_validation` | B2 + D2 Step 4 |
| `context_control_analysis` | B4 Step 2 |
| `exploit_construction_idor` | E1 |
| `exploit_construction_business_logic` | E4 |
| `exploit_construction_microservices` | E6 |
| `exploitability_evaluation` | B4 Step 3 |
| `evidence_validation` | B4 Step 1 reproduction |
| `attribute_scoring_rubric` | C1 0-10 tables only — **not** the formula |
| `fp_justification_template` | B5 |
| `fp_example_exemplars` | B6 (5-10 curated labelled cases) |


## What stays deferred

- **D1 AI-specific threats** (prompt injection, model poisoning, context confusion, hallucinated vulnerabilities). These need a dedicated `AISurface` sub-agent conditionally launched when AI components are detected. Deferred — documented as a future hook, not implemented in this pass.


## Why this design improves accuracy

1. **Arithmetic bugs disappear** — the VE's deterministic layer owns risk math; the LLM cannot produce `7.9 -> Critical`.
2. **Label drift disappears** — `triage_class` comes from an ordered decision tree in the VE's deterministic layer; the LLM cannot say "Critical/TP" when `reachability == no`.
3. **FPs become auditable** — every FP is validated against the B5 schema inside the VE stage, not left as a free-form note.
4. **Single source of truth** — each rule lives in exactly one place (a packet or a deterministic-layer function). No parallel drift between prompt and code.
5. **Regressions are testable** — B6 exemplars replayed through the VE's deterministic layer become a CI gate that fires on every change.
6. **Determinism** — the universal preamble's G7 rule ("if two runs would disagree, output `uncertain`") makes every LLM-layer output stable across runs, and the deterministic layer removes non-determinism from the verdict entirely.
