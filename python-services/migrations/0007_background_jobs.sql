CREATE TABLE IF NOT EXISTS background_jobs (
    id UUID PRIMARY KEY,
    scope TEXT NOT NULL CHECK (length(scope) BETWEEN 1 AND 80),
    idempotency_key TEXT NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 128),
    request_hash TEXT NOT NULL CHECK (request_hash ~ '^[0-9a-f]{64}$'),
    kind TEXT NOT NULL CHECK (kind IN ('run', 'suite', 'workflow_preview')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN
        ('queued', 'running', 'cancelling', 'completed', 'failed', 'cancelled', 'interrupted')),
    payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    checkpoint JSONB NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(checkpoint) = 'object'),
    result JSONB,
    error_code TEXT,
    cancel_requested BOOLEAN NOT NULL DEFAULT FALSE,
    owner_token UUID,
    lease_until TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    UNIQUE (scope, idempotency_key)
);
CREATE INDEX IF NOT EXISTS background_jobs_queue ON background_jobs(scope, status, created_at);
