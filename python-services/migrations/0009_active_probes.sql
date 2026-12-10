ALTER TABLE background_jobs DROP CONSTRAINT background_jobs_kind_check;
ALTER TABLE background_jobs ADD CONSTRAINT background_jobs_kind_check
    CHECK (kind IN ('run', 'suite', 'workflow_preview', 'site_scan', 'site_probe'));
