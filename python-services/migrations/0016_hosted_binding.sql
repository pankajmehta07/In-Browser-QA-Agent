CREATE TABLE IF NOT EXISTS hosted_database_binding (
    singleton BOOLEAN PRIMARY KEY DEFAULT TRUE CHECK (singleton),
    team_id TEXT NOT NULL CHECK (team_id ~ '^[A-Za-z0-9_-]{1,80}$'),
    bound_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
