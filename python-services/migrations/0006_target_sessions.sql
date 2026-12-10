CREATE TABLE IF NOT EXISTS target_auth_state (
    id UUID PRIMARY KEY,
    scope TEXT NOT NULL CHECK (length(scope) BETWEEN 1 AND 80),
    origin TEXT NOT NULL CHECK (length(origin) BETWEEN 1 AND 2048),
    kind TEXT NOT NULL CHECK (kind IN ('session', 'credential')),
    ciphertext TEXT NOT NULL CHECK (length(ciphertext) BETWEEN 1 AND 400000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    UNIQUE (scope, origin, kind),
    CHECK (expires_at > created_at)
);
