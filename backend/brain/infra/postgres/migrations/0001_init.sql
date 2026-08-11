-- ============================================================================
-- postgres-brain initial schema. Idempotent migrations.
-- ADR-005: separate Postgres instance from the platform's main Postgres.
-- Run once on first boot (entrypoint script wires this in).
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- ----------------------------------------------------------------------------
-- embeddings — one row per (org_id, atom_id, model_version)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS embeddings (
    id              BIGSERIAL PRIMARY KEY,
    org_id          INTEGER     NOT NULL,
    atom_id         TEXT        NOT NULL,
    atom_type       TEXT        NOT NULL,
    model_version   TEXT        NOT NULL,
    vector          vector(1024) NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, atom_id, model_version)
);

-- HNSW vector index (cosine).
CREATE INDEX IF NOT EXISTS embeddings_vector_hnsw
    ON embeddings USING hnsw (vector vector_cosine_ops)
    WITH (m = 16, ef_construction = 200);

CREATE INDEX IF NOT EXISTS embeddings_org_type
    ON embeddings (org_id, atom_type);

-- ----------------------------------------------------------------------------
-- audit_log — Merkle chain of every Brain API write
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    id              BIGSERIAL PRIMARY KEY,
    org_id          INTEGER     NOT NULL,
    request_id      TEXT,
    actor           TEXT,
    surface         TEXT,            -- e.g. "POST /atoms"
    payload_hash    TEXT        NOT NULL,  -- sha256 hex of canonicalized payload
    prev_hash       TEXT        NOT NULL,  -- sha256 of prev row's combined hash
    chain_hash      TEXT        NOT NULL,  -- sha256(prev_hash || payload_hash)
    signature       TEXT        NOT NULL,  -- HMAC-SHA256(BRAIN_AUDIT_HMAC_KEY, chain_hash)
    pii_redactions  INTEGER     NOT NULL DEFAULT 0,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS audit_log_org_created
    ON audit_log (org_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- feedback — surfaces (Slack reactions, IDE accept/reject, PR thumbs, FE votes)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS feedback (
    id              BIGSERIAL PRIMARY KEY,
    feedback_atom_id TEXT       NOT NULL UNIQUE,
    org_id          INTEGER     NOT NULL,
    target_atom_id  TEXT        NOT NULL,
    change_id       TEXT,
    actor           TEXT        NOT NULL,
    surface         TEXT        NOT NULL,
    verdict         TEXT        NOT NULL,
    weight          REAL        NOT NULL DEFAULT 1.0,
    comment         TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS feedback_org_target
    ON feedback (org_id, target_atom_id);

CREATE INDEX IF NOT EXISTS feedback_org_change
    ON feedback (org_id, change_id);

CREATE INDEX IF NOT EXISTS feedback_org_created
    ON feedback (org_id, created_at DESC);

-- ----------------------------------------------------------------------------
-- calibration — temperature scaling per (org_id, atom_type)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS calibration (
    id              BIGSERIAL PRIMARY KEY,
    org_id          INTEGER     NOT NULL,
    atom_type       TEXT        NOT NULL,
    method          TEXT        NOT NULL DEFAULT 'temperature_scaling',
    temperature     REAL        NOT NULL DEFAULT 1.0,
    sample_count    INTEGER     NOT NULL DEFAULT 0,
    ece_before      REAL,
    ece_after       REAL,
    fitted_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, atom_type, method)
);

-- ----------------------------------------------------------------------------
-- generic_connector_config — runtime YAML configs (ADR-011)
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS generic_connector_config (
    id              BIGSERIAL PRIMARY KEY,
    config_id       TEXT        NOT NULL,
    org_id          INTEGER     NOT NULL,
    name            TEXT        NOT NULL,
    spec_yaml       TEXT        NOT NULL,
    spec_hash       TEXT        NOT NULL,
    status          TEXT        NOT NULL DEFAULT 'staging',  -- staging | promoted | retired
    created_by      TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    promoted_at     TIMESTAMPTZ,
    UNIQUE (org_id, config_id)
);

CREATE INDEX IF NOT EXISTS gcc_org_status
    ON generic_connector_config (org_id, status);

-- ----------------------------------------------------------------------------
-- review_queue — uncertainty-sampled atoms for human triage
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS review_queue (
    id              BIGSERIAL PRIMARY KEY,
    org_id          INTEGER     NOT NULL,
    atom_id         TEXT        NOT NULL,
    atom_type       TEXT        NOT NULL,
    change_id       TEXT,
    confidence      REAL        NOT NULL,
    surfaced_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    triaged_at      TIMESTAMPTZ,
    triaged_by      TEXT,
    verdict         TEXT,
    UNIQUE (org_id, atom_id)
);

CREATE INDEX IF NOT EXISTS review_queue_pending
    ON review_queue (org_id, surfaced_at DESC)
    WHERE triaged_at IS NULL;
