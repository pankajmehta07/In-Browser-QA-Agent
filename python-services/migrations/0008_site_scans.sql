ALTER TABLE background_jobs DROP CONSTRAINT background_jobs_kind_check;
ALTER TABLE background_jobs ADD CONSTRAINT background_jobs_kind_check
    CHECK (kind IN ('run', 'suite', 'workflow_preview', 'site_scan'));

CREATE TABLE site_scans (
    job_id UUID PRIMARY KEY REFERENCES background_jobs(id) ON DELETE RESTRICT,
    scope TEXT NOT NULL CHECK (length(scope) BETWEEN 1 AND 80),
    report JSONB NOT NULL CHECK (jsonb_typeof(report) = 'object' AND octet_length(report::text) <= 1048576),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX site_scans_scope ON site_scans(scope, updated_at DESC);
