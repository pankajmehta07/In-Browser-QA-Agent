"""Scan evidence checkpoints fenced by the existing durable job lease."""

import json

from psycopg.types.json import Jsonb

from core.jobs import JobStorageError
from stores.job_store import JobStore


class ScanStore(JobStore):
    async def save_review(self, identity, expected_revision, result):
        if len(json.dumps(result, allow_nan=False).encode()) > 20000:
            raise JobStorageError("Model review exceeds the storage limit.")
        return await self._transaction(lambda connection: connection.execute("""UPDATE site_scans SET review=%s,
            review_report_revision=%s WHERE scope=%s AND job_id=%s AND revision=%s RETURNING revision""",
            (Jsonb(result), expected_revision, self.settings.scope, identity, expected_revision)).fetchone())

    async def save(self, identity, owner, report):
        if report.get("version") != 1 or len(json.dumps(report, ensure_ascii=False, allow_nan=False).encode()) > 900000:
            raise JobStorageError("Scan evidence exceeds its version or storage limit.")
        def operation(connection):
            job = connection.execute("""SELECT id FROM background_jobs WHERE id=%s AND scope=%s
                AND owner_token=%s AND kind IN ('site_scan','site_probe') AND status='running' AND NOT cancel_requested
                AND lease_until>NOW() FOR UPDATE""", (identity, self.settings.scope, owner)).fetchone()
            if job is None:
                return None
            return connection.execute("""INSERT INTO site_scans(job_id,scope,report) VALUES (%s,%s,%s)
                ON CONFLICT(job_id) DO UPDATE SET report=EXCLUDED.report,revision=site_scans.revision+1,updated_at=NOW()
                RETURNING revision""", (identity, self.settings.scope, Jsonb(report))).fetchone()
        return await self._transaction(operation)

    async def get(self, identity):
        return await self._transaction(lambda connection: connection.execute("""SELECT s.*,j.status AS job_status,j.error_code
            FROM site_scans s JOIN background_jobs j ON j.id=s.job_id AND j.scope=s.scope
            WHERE s.scope=%s AND s.job_id=%s""", (self.settings.scope, identity)).fetchone())

    async def list(self, limit=50):
        return await self._transaction(lambda connection: connection.execute("""SELECT s.job_id,s.revision,s.updated_at,
            j.status AS job_status,j.error_code,s.report->>'target' AS target,s.report->>'status' AS scan_status,
            jsonb_array_length(s.report->'pages') AS pages,jsonb_array_length(s.report->'findings') AS findings
            FROM site_scans s JOIN background_jobs j ON j.id=s.job_id AND j.scope=s.scope
            WHERE s.scope=%s ORDER BY s.updated_at DESC,s.job_id LIMIT %s""", (self.settings.scope, min(max(limit, 1), 100))).fetchall())
