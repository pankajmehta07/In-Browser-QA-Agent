CREATE TABLE IF NOT EXISTS suite_schedules (
    id UUID PRIMARY KEY,
    scope TEXT NOT NULL CHECK (length(scope) BETWEEN 1 AND 80),
    idempotency_key TEXT NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 128),
    request_hash TEXT NOT NULL CHECK (request_hash ~ '^[a-f0-9]{64}$'),
    target TEXT NOT NULL,
    payload JSONB NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    reason TEXT NOT NULL DEFAULT 'authorized',
    interval_minutes INTEGER NOT NULL CHECK (interval_minutes BETWEEN 60 AND 10080),
    max_runs INTEGER NOT NULL CHECK (max_runs BETWEEN 1 AND 24),
    run_count INTEGER NOT NULL DEFAULT 0 CHECK (run_count BETWEEN 0 AND 24),
    next_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_job_id UUID REFERENCES background_jobs(id),
    UNIQUE(scope, idempotency_key)
);
CREATE INDEX IF NOT EXISTS suite_schedules_due ON suite_schedules(scope, next_at) WHERE enabled;
