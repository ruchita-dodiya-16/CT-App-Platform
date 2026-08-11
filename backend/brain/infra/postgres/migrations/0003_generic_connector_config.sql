-- Ensure generic connector polling has its runtime config table even if an
-- older broad init migration was partially applied.
CREATE TABLE IF NOT EXISTS generic_connector_config (
    id BIGSERIAL PRIMARY KEY,
    config_id TEXT NOT NULL,
    org_id INTEGER NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    spec_yaml TEXT NOT NULL DEFAULT '',
    spec_hash TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'staging',
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    promoted_at TIMESTAMPTZ,
    config JSONB,
    mode TEXT NOT NULL DEFAULT 'dry_run',
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, config_id)
);

ALTER TABLE generic_connector_config
    ADD COLUMN IF NOT EXISTS name TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS spec_yaml TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS spec_hash TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'staging',
    ADD COLUMN IF NOT EXISTS created_by TEXT,
    ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ADD COLUMN IF NOT EXISTS promoted_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS config JSONB,
    ADD COLUMN IF NOT EXISTS mode TEXT NOT NULL DEFAULT 'dry_run',
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

CREATE INDEX IF NOT EXISTS gcc_org_status
    ON generic_connector_config (org_id, status);
