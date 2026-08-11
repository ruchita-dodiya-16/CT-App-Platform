-- 0004_readiness.sql — Per-Change Production Readiness Score, raw migration
-- Source: DESIGN §10.3, §15, §17.4, §18.8

BEGIN;

CREATE TABLE IF NOT EXISTS readiness_timeseries (
    snapshot_atom_id    TEXT        NOT NULL,
    org_id              INTEGER     NOT NULL,
    change_id           TEXT        NOT NULL,
    weights_version     TEXT        NOT NULL,
    score               INTEGER     NOT NULL CHECK (score BETWEEN 0 AND 100),
    score_unit          DOUBLE PRECISION NOT NULL CHECK (score_unit BETWEEN 0.0 AND 1.0),
    band                TEXT        NOT NULL CHECK (band IN ('ready','warn','blocked')),
    confidence          REAL        NOT NULL CHECK (confidence BETWEEN 0.0 AND 1.0),
    components_json     JSONB       NOT NULL,
    weights_json        JSONB       NOT NULL,
    sample_sizes_json   JSONB       NOT NULL,
    freshness_json      JSONB       NOT NULL,
    reasons_json        JSONB       NOT NULL DEFAULT '[]'::jsonb,
    contradictions_json JSONB       NOT NULL DEFAULT '[]'::jsonb,
    precedents_json     JSONB       NOT NULL DEFAULT '[]'::jsonb,
    presence_json       JSONB       NOT NULL DEFAULT '{}'::jsonb,
    missing_signals_json JSONB      NOT NULL DEFAULT '[]'::jsonb,
    evidence_atom_ids   TEXT[]      NOT NULL DEFAULT '{}',
    triggering_atom_id  TEXT,
    triggering_event_kind TEXT,
    supersedes          TEXT,
    degraded            BOOLEAN     NOT NULL DEFAULT FALSE,
    degraded_reason     TEXT,
    narrative           TEXT        NULL,
    compute_latency_ms  INTEGER     NOT NULL DEFAULT 0,
    release_window_id   TEXT,
    sprint_id           TEXT,
    service_id          TEXT,
    agent_kind          TEXT,
    is_ai_generated     BOOLEAN     NOT NULL DEFAULT FALSE,
    event_time          TIMESTAMPTZ NOT NULL,
    ingest_time         TIMESTAMPTZ NOT NULL DEFAULT now(),
    valid_from          TIMESTAMPTZ NOT NULL,
    valid_to            TIMESTAMPTZ,
    computed_at         TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (snapshot_atom_id, computed_at)
) PARTITION BY RANGE (computed_at);

CREATE TABLE IF NOT EXISTS readiness_timeseries_default PARTITION OF readiness_timeseries DEFAULT;

CREATE INDEX IF NOT EXISTS ix_rt_org_change_event ON readiness_timeseries (org_id, change_id, event_time DESC);
CREATE INDEX IF NOT EXISTS ix_rt_org_event ON readiness_timeseries (org_id, event_time DESC);
CREATE INDEX IF NOT EXISTS ix_rt_org_service_event ON readiness_timeseries (org_id, service_id, event_time DESC);
CREATE INDEX IF NOT EXISTS ix_rt_org_agent_event ON readiness_timeseries (org_id, agent_kind, event_time DESC);
CREATE INDEX IF NOT EXISTS ix_rt_org_sprint ON readiness_timeseries (org_id, sprint_id);
CREATE INDEX IF NOT EXISTS ix_rt_org_release_win ON readiness_timeseries (org_id, release_window_id);

CREATE TABLE IF NOT EXISTS readiness_weights_history (
    org_id      INTEGER NOT NULL,
    version     TEXT    NOT NULL,
    weights     JSONB   NOT NULL,
    thresholds  JSONB   NOT NULL,
    fit_at      TIMESTAMPTZ NOT NULL,
    n_samples   INTEGER NOT NULL CHECK (n_samples >= 0),
    fit_metrics JSONB   NOT NULL,
    PRIMARY KEY (org_id, version)
);

CREATE INDEX IF NOT EXISTS ix_rwh_org_fit_at ON readiness_weights_history (org_id, fit_at DESC);

INSERT INTO readiness_weights_history (org_id, version, weights, thresholds, fit_at, n_samples, fit_metrics)
SELECT
    o.org_id,
    'prs_v2',
    jsonb_build_object(
        'plan_check', 0.16, 'ci', 0.13, 'risk', 0.12, 'human_review', 0.10,
        'precedent', 0.12, 'rollback', 0.08, 'antipattern', 0.08,
        'service_crit', 0.09, 'agent_track', 0.12
    ),
    jsonb_build_object(
        'ready_score', 80, 'warn_score', 60,
        'ready_conf', 0.60, 'blocked_conf', 0.30,
        'severity_weight', jsonb_build_object('critical', 1.0, 'high', 0.5, 'medium', 0.2, 'low', 0.05)
    ),
    now(),
    0,
    jsonb_build_object('ece', null, 'brier', null, 'auroc', null, 'precision_at_blocked', null, 'recall_at_blocked', null)
-- The `organizations` table lives in the platform postgres, not postgres-brain.
-- Seed default weights for the standard dev/test orgs (1, 2). Production
-- backfills can append additional org_ids via:
--   INSERT INTO readiness_weights_history (...) VALUES (...) ON CONFLICT DO NOTHING;
FROM (VALUES (1), (2)) AS o(org_id)
ON CONFLICT (org_id, version) DO NOTHING;

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_readiness_sprint AS
SELECT
    org_id,
    sprint_id,
    MIN(event_time)::date AS sprint_start,
    MAX(event_time)::date AS sprint_end,
    COUNT(DISTINCT change_id) AS n_changes,
    AVG(score)::float8 AS mean_score,
    percentile_cont(0.50) WITHIN GROUP (ORDER BY score) AS p50_score,
    percentile_cont(0.90) WITHIN GROUP (ORDER BY score) AS p90_score,
    percentile_cont(0.10) WITHIN GROUP (ORDER BY score) AS p10_score,
    AVG((band='ready')::int)::float8 AS pct_ready,
    AVG((band='warn')::int)::float8 AS pct_warn,
    AVG((band='blocked')::int)::float8 AS pct_blocked,
    AVG(confidence)::float8 AS mean_confidence
FROM readiness_timeseries
WHERE sprint_id IS NOT NULL
GROUP BY org_id, sprint_id;
CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_rs_uniq ON mv_readiness_sprint (org_id, sprint_id);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_readiness_release_window AS
SELECT
    org_id,
    release_window_id,
    MIN(event_time) AS window_start,
    MAX(event_time) AS window_end,
    COUNT(DISTINCT change_id) AS n_changes,
    AVG(score)::float8 AS mean_score,
    MIN(score) AS min_score,
    AVG(confidence)::float8 AS confidence_index,
    jsonb_build_object(
      'ready', SUM((band='ready')::int),
      'warn', SUM((band='warn')::int),
      'blocked', SUM((band='blocked')::int)
    ) AS band_breakdown,
    SUM((band='blocked')::int) AS n_critical_blockers
FROM readiness_timeseries
WHERE release_window_id IS NOT NULL
GROUP BY org_id, release_window_id;
CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_rrw_uniq ON mv_readiness_release_window (org_id, release_window_id);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_readiness_by_service AS
SELECT
    org_id,
    service_id,
    date_trunc('week', event_time)::date AS week_start,
    COUNT(DISTINCT change_id) AS n_changes,
    AVG(score)::float8 AS mean_score,
    AVG(confidence)::float8 AS mean_confidence,
    AVG((band='blocked')::int)::float8 AS pct_blocked
FROM readiness_timeseries
WHERE service_id IS NOT NULL
GROUP BY org_id, service_id, date_trunc('week', event_time);
CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_rbs_uniq ON mv_readiness_by_service (org_id, service_id, week_start);

CREATE MATERIALIZED VIEW IF NOT EXISTS mv_readiness_by_agent_kind AS
SELECT
    org_id,
    agent_kind,
    date_trunc('week', event_time)::date AS week_start,
    COUNT(DISTINCT change_id) AS n_changes,
    AVG(score)::float8 AS mean_score,
    AVG(confidence)::float8 AS mean_confidence,
    AVG((band='blocked')::int)::float8 AS pct_blocked
FROM readiness_timeseries
WHERE agent_kind IS NOT NULL
GROUP BY org_id, agent_kind, date_trunc('week', event_time);
CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_rba_uniq ON mv_readiness_by_agent_kind (org_id, agent_kind, week_start);

-- The `change_authors` table is populated by a Brain extractor and may not
-- exist on a fresh postgres-brain. Guard the MV so the migration succeeds on
-- first-light; re-running this migration after the extractor has created
-- `change_authors` will materialize the view.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.tables
        WHERE table_schema = 'public' AND table_name = 'change_authors'
    ) THEN
        EXECUTE $mv$
            CREATE MATERIALIZED VIEW IF NOT EXISTS mv_readiness_by_author AS
            SELECT
                rt.org_id,
                c.author_id,
                date_trunc('week', rt.event_time)::date AS week_start,
                COUNT(DISTINCT rt.change_id) AS n_changes,
                AVG(rt.score)::float8 AS mean_score,
                AVG(rt.confidence)::float8 AS mean_confidence
            FROM readiness_timeseries rt
            JOIN change_authors c USING (change_id)
            GROUP BY rt.org_id, c.author_id, date_trunc('week', rt.event_time);
        $mv$;
        EXECUTE 'CREATE UNIQUE INDEX IF NOT EXISTS ix_mv_rby_author_uniq ON mv_readiness_by_author (org_id, author_id, week_start)';
    ELSE
        RAISE NOTICE 'Skipping mv_readiness_by_author: change_authors table not yet present (will be created on next migration run after extractor populates it).';
    END IF;
END$$;

COMMIT;
