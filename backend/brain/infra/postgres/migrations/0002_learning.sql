-- ============================================================================
-- 0002_learning.sql — extends the schema for the learning subsystem,
-- generic-connector store and reranker fine-tune bookkeeping.
-- Idempotent.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- feedback — extra columns used by calibration + reranker fine-tune
-- ----------------------------------------------------------------------------
ALTER TABLE feedback
    ADD COLUMN IF NOT EXISTS target_atom_type      TEXT,
    ADD COLUMN IF NOT EXISTS predicted_confidence  REAL,
    ADD COLUMN IF NOT EXISTS observed_correctness  INTEGER,    -- 0/1
    ADD COLUMN IF NOT EXISTS query_text            TEXT,
    ADD COLUMN IF NOT EXISTS passage_text          TEXT;

CREATE INDEX IF NOT EXISTS feedback_org_atom_type
    ON feedback (org_id, target_atom_type);

-- ----------------------------------------------------------------------------
-- calibration — add Platt scaling coefficients + alias columns used by code
-- ----------------------------------------------------------------------------
ALTER TABLE calibration
    ADD COLUMN IF NOT EXISTS t           REAL,    -- alias of temperature; updated together
    ADD COLUMN IF NOT EXISTS a           REAL,    -- Platt scaling slope
    ADD COLUMN IF NOT EXISTS b           REAL,    -- Platt scaling intercept
    ADD COLUMN IF NOT EXISTS n_samples   INTEGER,
    ADD COLUMN IF NOT EXISTS fit_at      TIMESTAMPTZ;

-- Backfill aliases on every write via trigger.
CREATE OR REPLACE FUNCTION calibration_sync_aliases() RETURNS TRIGGER AS $$
BEGIN
    NEW.t            := COALESCE(NEW.t, NEW.temperature);
    NEW.temperature  := COALESCE(NEW.temperature, NEW.t, 1.0);
    NEW.fit_at       := COALESCE(NEW.fit_at, NEW.fitted_at, NOW());
    NEW.fitted_at    := COALESCE(NEW.fitted_at, NEW.fit_at);
    NEW.n_samples    := COALESCE(NEW.n_samples, NEW.sample_count, 0);
    NEW.sample_count := COALESCE(NEW.sample_count, NEW.n_samples, 0);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS calibration_sync_aliases_trg ON calibration;
CREATE TRIGGER calibration_sync_aliases_trg
    BEFORE INSERT OR UPDATE ON calibration
    FOR EACH ROW EXECUTE FUNCTION calibration_sync_aliases();

-- ----------------------------------------------------------------------------
-- generic_connector_config — JSON-shaped config + mode used at runtime
-- ----------------------------------------------------------------------------
ALTER TABLE generic_connector_config
    ADD COLUMN IF NOT EXISTS config      JSONB,
    ADD COLUMN IF NOT EXISTS mode        TEXT NOT NULL DEFAULT 'dry_run',
    ADD COLUMN IF NOT EXISTS updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW();

-- ----------------------------------------------------------------------------
-- review_queue — column aliases used by the learning + frontend code
-- ----------------------------------------------------------------------------
ALTER TABLE review_queue
    ADD COLUMN IF NOT EXISTS summary     TEXT,
    ADD COLUMN IF NOT EXISTS queued_at   TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS status      TEXT NOT NULL DEFAULT 'pending',
    ADD COLUMN IF NOT EXISTS reviewer    TEXT,
    ADD COLUMN IF NOT EXISTS decided_at  TIMESTAMPTZ;

CREATE OR REPLACE FUNCTION review_queue_sync_aliases() RETURNS TRIGGER AS $$
BEGIN
    NEW.queued_at   := COALESCE(NEW.queued_at, NEW.surfaced_at, NOW());
    NEW.surfaced_at := COALESCE(NEW.surfaced_at, NEW.queued_at);
    NEW.decided_at  := COALESCE(NEW.decided_at, NEW.triaged_at);
    NEW.triaged_at  := COALESCE(NEW.triaged_at, NEW.decided_at);
    NEW.reviewer    := COALESCE(NEW.reviewer, NEW.triaged_by);
    NEW.triaged_by  := COALESCE(NEW.triaged_by, NEW.reviewer);
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS review_queue_sync_aliases_trg ON review_queue;
CREATE TRIGGER review_queue_sync_aliases_trg
    BEFORE INSERT OR UPDATE ON review_queue
    FOR EACH ROW EXECUTE FUNCTION review_queue_sync_aliases();

-- ----------------------------------------------------------------------------
-- reranker_runs — bookkeeping for monthly LoRA fine-tune jobs
-- ----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reranker_runs (
    id              BIGSERIAL PRIMARY KEY,
    run_id          TEXT NOT NULL UNIQUE,
    candidate_p10   REAL,
    current_p10     REAL,
    delta           REAL,
    promoted        BOOLEAN NOT NULL DEFAULT FALSE,
    evaluated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS reranker_runs_evaluated
    ON reranker_runs (evaluated_at DESC);
