// 003_readiness.cypher — DESIGN §9.2, §19.3
CREATE CONSTRAINT readiness_atom_id IF NOT EXISTS
FOR (n:ReadinessSnapshotAtom) REQUIRE n.atom_id IS UNIQUE;

CREATE INDEX readiness_change_event IF NOT EXISTS
FOR (n:ReadinessSnapshotAtom) ON (n.change_id, n.event_time);

CREATE INDEX readiness_org_event IF NOT EXISTS
FOR (n:ReadinessSnapshotAtom) ON (n.org_id, n.event_time);

// Formalise edge types referenced in EdgeType enum.
