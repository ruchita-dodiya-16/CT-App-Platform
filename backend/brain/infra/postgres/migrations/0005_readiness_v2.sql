-- 0005_readiness_v2.sql — PRS v2 schema extension + internal tables

BEGIN;

ALTER TABLE readiness_timeseries
    ADD COLUMN IF NOT EXISTS project_id            TEXT,
    ADD COLUMN IF NOT EXISTS repo_full_name        TEXT,
    ADD COLUMN IF NOT EXISTS pr_number             INTEGER,
    ADD COLUMN IF NOT EXISTS change_status         TEXT,
    ADD COLUMN IF NOT EXISTS merged_at             TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS service_criticality   TEXT,
    ADD COLUMN IF NOT EXISTS blast_radius          INTEGER,
    ADD COLUMN IF NOT EXISTS impact_weight         DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    ADD COLUMN IF NOT EXISTS is_policy_blocked     BOOLEAN          NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS evidence_completeness REAL             NOT NULL DEFAULT 0.0;

ALTER TABLE readiness_timeseries
    DROP CONSTRAINT IF EXISTS readiness_timeseries_change_status_chk;
ALTER TABLE readiness_timeseries
    ADD CONSTRAINT readiness_timeseries_change_status_chk
    CHECK (change_status IS NULL OR change_status IN
        ('intent','open','merged','closed','rolled_back'));

ALTER TABLE readiness_timeseries
    DROP CONSTRAINT IF EXISTS readiness_timeseries_service_crit_chk;
ALTER TABLE readiness_timeseries
    ADD CONSTRAINT readiness_timeseries_service_crit_chk
    CHECK (service_criticality IS NULL OR service_criticality IN
        ('tier_0','tier_1','tier_2','tier_3','unknown'));

CREATE INDEX IF NOT EXISTS ix_rt_org_project_event
    ON readiness_timeseries (org_id, project_id, computed_at);
CREATE INDEX IF NOT EXISTS ix_rt_org_project_status_event
    ON readiness_timeseries (org_id, project_id, change_status, computed_at);
CREATE INDEX IF NOT EXISTS ix_rt_org_project_pr
    ON readiness_timeseries (org_id, project_id, pr_number);

CREATE TABLE IF NOT EXISTS prs_internal_decision_signals (
    id                         BIGSERIAL PRIMARY KEY,
    org_id                     INTEGER     NOT NULL,
    change_id                  TEXT,
    snapshot_atom_id           TEXT,
    surface                    TEXT        NOT NULL,
    actor_hash                 TEXT,
    action_taken               TEXT        NOT NULL,
    score_at_decision          INTEGER,
    project_score_at_decision  DOUBLE PRECISION,
    projected_score_if_merged  DOUBLE PRECISION,
    rationale_hash             TEXT,
    selected_reason_codes      JSONB       NOT NULL DEFAULT '[]'::jsonb,
    selected_action_codes      JSONB       NOT NULL DEFAULT '[]'::jsonb,
    observed_outcome           JSONB,
    outcome_observed_at        TIMESTAMPTZ,
    payload_jsonb              JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE prs_internal_decision_signals IS 'Internal system table; not for customer surfaces.';

-- date_trunc(text, timestamptz) is STABLE in Postgres (not IMMUTABLE), so it
-- cannot be used directly in an index expression. Truncation to 'second' on a
-- timestamptz value is in fact deterministic — wrap it in an IMMUTABLE SQL
-- function so we can index by it for idempotency.
CREATE OR REPLACE FUNCTION prs_truncate_to_second(ts TIMESTAMPTZ)
    RETURNS TIMESTAMPTZ
    LANGUAGE sql
    IMMUTABLE
    PARALLEL SAFE
    AS $func$ SELECT date_trunc('second', $1) $func$;

CREATE UNIQUE INDEX IF NOT EXISTS ix_pids_idem
    ON prs_internal_decision_signals
    (org_id, snapshot_atom_id, actor_hash, action_taken, prs_truncate_to_second(created_at));
CREATE INDEX IF NOT EXISTS ix_pids_org_change
    ON prs_internal_decision_signals (org_id, change_id, created_at DESC);

CREATE TABLE IF NOT EXISTS prs_internal_weight_proposals (
    id            BIGSERIAL PRIMARY KEY,
    org_id        INTEGER      NOT NULL,
    version       TEXT         NOT NULL,
    weights_jsonb JSONB        NOT NULL,
    basis_jsonb   JSONB        NOT NULL DEFAULT '{}'::jsonb,
    fit_metrics   JSONB        NOT NULL DEFAULT '{}'::jsonb,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now(),
    promoted_at   TIMESTAMPTZ,
    UNIQUE (org_id, version)
);
COMMENT ON TABLE prs_internal_weight_proposals IS 'Internal system table; not for customer surfaces.';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'brain_internal_worker') THEN
        CREATE ROLE brain_internal_worker NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'brain_api_public') THEN
        CREATE ROLE brain_api_public NOLOGIN;
    END IF;
END$$;

REVOKE ALL ON prs_internal_decision_signals FROM PUBLIC;
REVOKE ALL ON prs_internal_weight_proposals FROM PUBLIC;
REVOKE ALL ON prs_internal_decision_signals FROM brain_api_public;
REVOKE ALL ON prs_internal_weight_proposals FROM brain_api_public;
GRANT SELECT, INSERT, UPDATE ON prs_internal_decision_signals TO brain_internal_worker;
GRANT SELECT, INSERT, UPDATE ON prs_internal_weight_proposals TO brain_internal_worker;
GRANT USAGE, SELECT ON SEQUENCE prs_internal_decision_signals_id_seq TO brain_internal_worker;
GRANT USAGE, SELECT ON SEQUENCE prs_internal_weight_proposals_id_seq TO brain_internal_worker;

COMMIT;
