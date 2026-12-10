CREATE TABLE IF NOT EXISTS reviewed_import_previews (
    id UUID PRIMARY KEY, scope TEXT NOT NULL, digest TEXT NOT NULL, data JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), expires_at TIMESTAMPTZ NOT NULL DEFAULT NOW()+INTERVAL '15 minutes'
);
CREATE TABLE IF NOT EXISTS reviewed_import_items (
    scope TEXT NOT NULL, source_digest TEXT NOT NULL, source_id UUID NOT NULL,
    destination_id UUID NOT NULL, source_revision INTEGER, source_history JSONB NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY(scope, source_digest, source_id)
);
