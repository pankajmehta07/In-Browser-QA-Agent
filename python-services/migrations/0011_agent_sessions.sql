ALTER TABLE background_jobs DROP CONSTRAINT background_jobs_kind_check;
ALTER TABLE background_jobs ADD CONSTRAINT background_jobs_kind_check
    CHECK (kind IN ('run','suite','workflow_preview','site_scan','site_probe','page_agent'));

CREATE TABLE agent_sessions (
    scope TEXT NOT NULL,
    id UUID NOT NULL REFERENCES background_jobs(id),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    data JSONB NOT NULL CHECK (jsonb_typeof(data)='object'),
    token_limit INTEGER NOT NULL CHECK (token_limit BETWEEN 1000 AND 500000),
    budget_tokens BIGINT NOT NULL DEFAULT 0 CHECK (budget_tokens >= 0),
    explorer_tokens BIGINT NOT NULL DEFAULT 0 CHECK (explorer_tokens >= 0),
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (scope,id)
);
CREATE TABLE agent_observations (
    scope TEXT NOT NULL,
    session_id UUID NOT NULL,
    identity TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    snapshot JSONB NOT NULL CHECK (jsonb_typeof(snapshot)='object'),
    PRIMARY KEY (scope,session_id,identity),
    UNIQUE (scope,session_id,ordinal),
    FOREIGN KEY (scope,session_id) REFERENCES agent_sessions(scope,id)
);
CREATE TABLE agent_transitions (
    scope TEXT NOT NULL,
    session_id UUID NOT NULL,
    ordinal INTEGER NOT NULL,
    source TEXT NOT NULL,
    destination TEXT NOT NULL,
    action JSONB NOT NULL,
    PRIMARY KEY (scope,session_id,ordinal),
    FOREIGN KEY (scope,session_id,source) REFERENCES agent_observations(scope,session_id,identity),
    FOREIGN KEY (scope,session_id,destination) REFERENCES agent_observations(scope,session_id,identity)
);
CREATE TABLE agent_ai_reservations (
    request_id UUID PRIMARY KEY REFERENCES ai_requests(id),
    scope TEXT NOT NULL,
    session_id UUID NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('explore','plan','critic')),
    FOREIGN KEY (scope,session_id) REFERENCES agent_sessions(scope,id)
);
