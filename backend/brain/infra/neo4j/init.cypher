// ============================================================================
// Neo4j init — constraints + indexes + vector + full-text
// Idempotent. Re-run on every brain-api start (the Python client owns this).
// V1 plan §8d.2 #6.
// ============================================================================

// ---- Atom labels we use --------------------------------------------------
// We label every node TWICE: :Atom (generic) plus the specific atom-type label
// (:Code, :Function, :Decision, :ChangeAtom, ...). This lets cross-type scans
// hit the (org_id, type) composite index AND keeps per-type indexes hot.

// ---- Composite index for tenant scans (V1 §8d.2 #6) ----------------------
CREATE INDEX atom_org_type IF NOT EXISTS
FOR (n:Atom) ON (n.org_id, n.type);

// ---- Composite index for Change-scoped traversal (week 2) ----------------
CREATE INDEX atom_org_change IF NOT EXISTS
FOR (n:Atom) ON (n.org_id, n.change_id);

// ---- Range index on event_time + org_id (V1 §8d.2 #6) --------------------
CREATE INDEX atom_event_time IF NOT EXISTS
FOR (n:Atom) ON (n.event_time, n.org_id);

// ---- Source / detection_method (audit + provenance scans) ----------------
CREATE INDEX atom_source IF NOT EXISTS
FOR (n:Atom) ON (n.source_system);

// ---- Currency: superseded_by IS NULL ⇒ "current truth" -------------------
CREATE INDEX atom_currency IF NOT EXISTS
FOR (n:Atom) ON (n.org_id, n.superseded_by);

// ---- Per-type useful indexes ---------------------------------------------
CREATE INDEX change_status IF NOT EXISTS
FOR (n:ChangeAtom) ON (n.org_id, n.status);

CREATE INDEX change_owner IF NOT EXISTS
FOR (n:ChangeAtom) ON (n.org_id, n.primary_owner);

CREATE INDEX policy_org IF NOT EXISTS
FOR (n:PolicyAtom) ON (n.org_id);

CREATE INDEX threat_severity IF NOT EXISTS
FOR (n:ThreatAtom) ON (n.org_id, n.severity);

CREATE INDEX dependency_purl IF NOT EXISTS
FOR (n:DependencyAtom) ON (n.org_id, n.purl);

CREATE INDEX external_intel_extid IF NOT EXISTS
FOR (n:ExternalIntelAtom) ON (n.kind, n.external_id);

// ---- Vector index — HNSW, m=16, ef=200 (V1 §8d.2 #6) ---------------------
// 1024-dim Voyage code-3 / BGE-M3 vectors live on `:Atom.embedding`.
CREATE VECTOR INDEX atom_embedding IF NOT EXISTS
FOR (n:Atom) ON (n.embedding)
OPTIONS {
  indexConfig: {
    `vector.dimensions`: 1024,
    `vector.similarity_function`: 'cosine',
    `vector.hnsw.m`: 16,
    `vector.hnsw.ef_construction`: 200
  }
};

// ---- Full-text index on payload.summary ---------------------------------
CREATE FULLTEXT INDEX atom_summary_fts IF NOT EXISTS
FOR (n:Atom) ON EACH [n.summary, n.title];

// ---- Edge indexes --------------------------------------------------------
// Neo4j 5 requires a relationship type for relationship indexes. We index the
// edges most commonly traversed in Change-scoped queries.
CREATE INDEX rel_touches_org IF NOT EXISTS
FOR ()-[r:TOUCHES]-() ON (r.org_id);
CREATE INDEX rel_replaced_by_org IF NOT EXISTS
FOR ()-[r:REPLACED_BY]-() ON (r.org_id);
CREATE INDEX rel_introduces_risk_org IF NOT EXISTS
FOR ()-[r:INTRODUCES_RISK]-() ON (r.org_id);
CREATE INDEX rel_evidence_for_org IF NOT EXISTS
FOR ()-[r:EVIDENCE_FOR]-() ON (r.org_id);

// ---- Uniqueness on (org_id, id) ------------------------------------------
// Keep this last so existing dirty volumes with duplicate historical atoms do
// not prevent critical read/vector indexes from being created during bootstrap.
CREATE CONSTRAINT atom_org_id_unique IF NOT EXISTS
FOR (n:Atom) REQUIRE (n.org_id, n.id) IS UNIQUE;

// ---- ChangeAtom labelling helper ----------------------------------------
// Convenience: anything written as a :ChangeAtom should also be :Atom; the
// extractors enforce this on MERGE.
