CREATE TABLE IF NOT EXISTS brain_raw_events (
    id SERIAL PRIMARY KEY,
    schema_version VARCHAR(50) NOT NULL,
    producer VARCHAR(100) NOT NULL,
    auth_subject VARCHAR(100) NOT NULL,
    org_id INTEGER NOT NULL,
    event_id VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(255) NOT NULL,
    source VARCHAR(50) NOT NULL,
    category VARCHAR(50) NOT NULL,
    event_type VARCHAR(100) NOT NULL,
    external_id VARCHAR(255) NOT NULL,
    payload_hash VARCHAR(64) NOT NULL,
    extractor_key VARCHAR(100) NOT NULL,
    artifact_type VARCHAR(100) NOT NULL,
    status VARCHAR(30) NOT NULL DEFAULT 'accepted',
    occurred_at TIMESTAMP NOT NULL,
    received_at TIMESTAMP NOT NULL DEFAULT NOW(),
    traceparent VARCHAR(255) NULL,
    envelope JSONB NOT NULL,
    normalized_artifact JSONB NOT NULL,
    error_message TEXT NULL,
    CONSTRAINT uq_brain_raw_events_org_idempotency UNIQUE (org_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_brain_raw_events_source_category
    ON brain_raw_events (source, category);

CREATE INDEX IF NOT EXISTS idx_brain_raw_events_received_at
    ON brain_raw_events (received_at);
