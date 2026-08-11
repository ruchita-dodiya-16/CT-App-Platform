# ADR-013: The Change is the visible primitive of V1

Status: Accepted (V1, week 1)

## Context

Customers and PMs do not think in "atoms" or "edges". They think in "the
work I am doing". Without a single durable handle for that work, the Brain
is a pile of disconnected facts.

## Decision

- Introduce **`ChangeAtom`** as an additive umbrella over the existing atom
  model. It is just another atom subclass — same supersession, same
  bi-temporal model, same RBAC.
- Every existing atom carries an optional `change_id: Optional[str]` plus a
  `change_id_confidence: float`.
- The **`change_correlator`** is the only authority on minting and
  propagating `change_id`. Priority order:
  1. `secure_intent` MCP call → mint
  2. Git trailer `Change-Id: chg_<ulid>`
  3. Branch name `chg_<ulid>/...`
  4. PR description marker `<!-- change-id: chg_<ulid> -->`
  5. Path + author + time similarity match (confidence < 0.8)
  6. Incident back-link (within 30d window)
- ChangeAtom is queryable everywhere: REST `/changes/{id}/timeline`, MCP
  `brain.change.timeline`, SDK `client.change(id).timeline()`, frontend
  "Changes" tab.
- **Workflow state is NOT owned here.** GitHub / ADO / governance remain
  sources of truth. We observe and record.
- **Out of V1**: `PlanAtom` revisions (V2), full Behavioral Fingerprints
  (V2), full Decision Ledger UI (V2), Intent → Implementation drift engine
  (V2). Substrate for all of these is V1-ready.

## Consequences

- One new atom type, one new field on `BaseAtom`, one new extractor, one
  new assembler strategy, four new API endpoints, one new MCP tool, one new
  frontend tab.
- Folds into existing weeks 1, 5, 10, 11, 18 with zero schedule slip.
- The Decision Ledger, agent-provenance compliance report, and Risk Lineage
  become trivial Cypher queries once `change_id` is present.

## Alternatives considered

- A standalone "Change" microservice: rejected — would re-implement RBAC,
  bus, audit, calibration. Atom-as-umbrella reuses everything.
