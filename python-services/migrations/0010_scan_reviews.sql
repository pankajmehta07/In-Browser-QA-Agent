ALTER TABLE site_scans
    ADD COLUMN review JSONB CHECK (review IS NULL OR (jsonb_typeof(review)='object' AND octet_length(review::text) <= 32768)),
    ADD COLUMN review_report_revision INTEGER CHECK (review_report_revision IS NULL OR review_report_revision > 0),
    ADD CONSTRAINT site_scan_review_binding CHECK ((review IS NULL) = (review_report_revision IS NULL));
