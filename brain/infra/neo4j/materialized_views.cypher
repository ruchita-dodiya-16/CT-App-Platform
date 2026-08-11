// ============================================================================
// Materialized views — refreshed nightly by linkers/materialized_view_builder.
// V1 plan §8d.2 #4 + addendum §2.3 #4.
//
// Neo4j Community has no "materialized view" object. We model these as
// per-org node sets with `:View:<name>` labels rebuilt by the cron.
// Idempotent (DETACH DELETE per-org before recreate).
// ============================================================================

// =============== service_ownership_view ====================================
// (:View:ServiceOwnership {org_id, service_id, owner_person_id, score})
//   one row per (service, owner) pair, scored by historical commit volume.
//   Refreshed nightly.

// =============== recent_critical_cves_per_repo_view ========================
// (:View:RecentCriticalCVEsPerRepo {org_id, repo, count, max_cvss})
//   one row per repo with at least one critical CVE in last 90d.

// =============== top_threats_per_path_view =================================
// (:View:TopThreatsPerPath {org_id, repo, path, threat_count, top_severity})
//   one row per (repo, path) with rolling top-N threats.

// =============== policy_to_path_view =======================================
// (:View:PolicyToPath {org_id, policy_id, path_glob}) precomputed APPLIES_TO.

// =============== change_timeline_view ======================================
// One row per Change with the precomputed timeline JSON serialized to
// `events_json` so the change_view assembler strategy can return in <100ms.
// (:View:ChangeTimeline {org_id, change_id, last_event_at, events_json,
//   readiness_score, readiness_band})

// =============== precedent_kNN_view (addendum §2.3 #4) =====================
// (:View:PrecedentKNN {org_id, change_id, neighbor_change_id, similarity,
//   outcome}) — top-k similar Changes per Change with their outcomes.
//   k=10, similarity >= 0.7, outcome ∈ {clean, incident}.

// ----------------------------------------------------------------------------
// Each view's actual builder query is in
// brain/linkers/materialized_view_builder.py — kept in Python for ergonomics
// (org-loop, batch writes, retry). This file is the schema reference + the
// labels that the rebuild MERGEs into.
// ----------------------------------------------------------------------------

// Index every view by (org_id, primary_key) so the assembler reads in O(1).
CREATE INDEX view_service_ownership_idx IF NOT EXISTS
FOR (v:ServiceOwnership) ON (v.org_id, v.service_id);

CREATE INDEX view_recent_cves_idx IF NOT EXISTS
FOR (v:RecentCriticalCVEsPerRepo) ON (v.org_id, v.repo);

CREATE INDEX view_top_threats_idx IF NOT EXISTS
FOR (v:TopThreatsPerPath) ON (v.org_id, v.repo, v.path);

CREATE INDEX view_policy_path_idx IF NOT EXISTS
FOR (v:PolicyToPath) ON (v.org_id, v.policy_id);

CREATE INDEX view_change_timeline_idx IF NOT EXISTS
FOR (v:ChangeTimeline) ON (v.org_id, v.change_id);

CREATE INDEX view_precedent_knn_idx IF NOT EXISTS
FOR (v:PrecedentKNN) ON (v.org_id, v.change_id);
