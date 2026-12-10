CREATE TABLE agent_publications (
    scope TEXT NOT NULL,
    session_id UUID NOT NULL,
    case_id TEXT NOT NULL,
    case_digest TEXT NOT NULL,
    test_id UUID REFERENCES tests(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scope,session_id,case_id,case_digest),
    FOREIGN KEY (scope,session_id) REFERENCES agent_sessions(scope,id)
);
