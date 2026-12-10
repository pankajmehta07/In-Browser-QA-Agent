CREATE TABLE agent_messages (
    scope TEXT NOT NULL,
    session_id UUID NOT NULL,
    job_id UUID NOT NULL REFERENCES background_jobs(id),
    role TEXT NOT NULL CHECK (role IN ('user','assistant')),
    content TEXT NOT NULL CHECK (length(content) BETWEEN 1 AND 2000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (scope,session_id,job_id,role),
    FOREIGN KEY (scope,session_id) REFERENCES agent_sessions(scope,id)
);
