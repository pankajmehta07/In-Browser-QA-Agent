"""PostgreSQL queue with atomic claims and fenced, non-replayed execution."""

import asyncio
import json
import uuid

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from core.jobs import JobConflict, JobStorageError
from stores.db import _build_conninfo


class JobStore:
    def __init__(self, settings):
        self.settings = settings

    async def _transaction(self, operation):
        def run():
            with psycopg.connect(_build_conninfo(), row_factory=dict_row, connect_timeout=5) as connection:
                connection.execute("SET statement_timeout = '5s'")
                return operation(connection)
        try:
            return await asyncio.to_thread(run)
        except JobConflict:
            raise
        except Exception:
            raise JobStorageError("Job storage is unavailable. Check job status before retrying any submission or execution.") from None

    async def find_key(self, key):
        return await self._transaction(lambda connection: connection.execute(
            "SELECT * FROM background_jobs WHERE scope=%s AND idempotency_key=%s", (self.settings.scope, key)).fetchone())

    async def enqueue(self, key, digest, kind, payload):
        def insert(connection):
            checkpoint = {"units": [{"test_id": unit["test_id"], "revision": unit["revision"], "state": "pending"}
                                    for unit in payload.get("units", [])]}
            connection.execute("""INSERT INTO background_jobs(id, scope, idempotency_key, request_hash, kind, payload, checkpoint)
                VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(scope,idempotency_key) DO NOTHING""",
                (uuid.uuid4(), self.settings.scope, key, digest, kind, Jsonb(payload), Jsonb(checkpoint)))
            row = connection.execute("SELECT * FROM background_jobs WHERE scope=%s AND idempotency_key=%s",
                                     (self.settings.scope, key)).fetchone()
            if row["request_hash"] != digest:
                raise JobConflict("This idempotency key belongs to a different request.")
            return row
        return await self._transaction(insert)

    async def get(self, identity):
        return await self._transaction(lambda connection: connection.execute(
            "SELECT * FROM background_jobs WHERE scope=%s AND id=%s", (self.settings.scope, identity)).fetchone())

    async def list(self, limit=50):
        return await self._transaction(lambda connection: connection.execute(
            "SELECT id,kind,status,created_at,started_at,finished_at,cancel_requested,error_code,checkpoint FROM background_jobs WHERE scope=%s ORDER BY created_at DESC,id LIMIT %s",
            (self.settings.scope, min(max(limit, 1), 100))).fetchall())

    async def recover(self):
        return await self._transaction(lambda connection: connection.execute("""UPDATE background_jobs
            SET status='interrupted', error_code='worker_lease_expired', finished_at=NOW(), owner_token=NULL
            WHERE scope=%s AND status IN ('running','cancelling') AND lease_until<NOW()""", (self.settings.scope,)).rowcount)

    async def claim(self):
        def claim(connection):
            # Serialize claims in this operator namespace; only one active job.
            connection.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("background-jobs:" + self.settings.scope,))
            if connection.execute("SELECT 1 FROM background_jobs WHERE scope=%s AND status IN ('running','cancelling') LIMIT 1",
                                  (self.settings.scope,)).fetchone():
                return None
            row = connection.execute("""SELECT id FROM background_jobs WHERE scope=%s AND status='queued'
                AND NOT cancel_requested ORDER BY created_at,id FOR UPDATE SKIP LOCKED LIMIT 1""", (self.settings.scope,)).fetchone()
            if row is None:
                return None
            return connection.execute("""UPDATE background_jobs SET status='running', owner_token=%s,
                lease_until=NOW()+make_interval(secs=>%s), started_at=COALESCE(started_at,NOW()), finished_at=NULL
                WHERE id=%s RETURNING *""", (uuid.uuid4(), self.settings.lease_seconds, row["id"])).fetchone()
        return await self._transaction(claim)

    async def pulse(self, identity, owner):
        return await self._transaction(lambda connection: connection.execute("""UPDATE background_jobs
            SET lease_until=NOW()+make_interval(secs=>%s) WHERE scope=%s AND id=%s AND owner_token=%s
            AND status IN ('running','cancelling') AND lease_until>NOW() RETURNING cancel_requested""",
            (self.settings.lease_seconds, self.settings.scope, identity, owner)).fetchone())

    async def progress(self, identity, owner, checkpoint, *, allow_cancelling=False):
        return await self._transaction(lambda connection: connection.execute("""UPDATE background_jobs
            SET checkpoint=%s WHERE scope=%s AND id=%s AND owner_token=%s AND status IN ('running','cancelling')
            AND (NOT cancel_requested OR %s) AND lease_until>NOW() RETURNING id""",
            (Jsonb(checkpoint), self.settings.scope, identity, owner, allow_cancelling)).fetchone())

    async def finish(self, identity, owner, status, *, result=None, error_code=None):
        if status not in {"completed", "failed", "interrupted", "cancelled"} or len(json.dumps(result).encode()) > 1048576:
            raise JobStorageError("Job output could not be finalized. Review checkpoints and saved run history before retrying.")
        return await self._transaction(lambda connection: connection.execute("""UPDATE background_jobs
            SET status=CASE WHEN cancel_requested AND %s='completed' THEN 'cancelled' ELSE %s END,
                result=%s,error_code=%s,finished_at=NOW(),owner_token=NULL
            WHERE scope=%s AND id=%s AND owner_token=%s AND status IN ('running','cancelling')
            AND lease_until>NOW() RETURNING *""", (status, status, Jsonb(result), error_code,
                self.settings.scope, identity, owner)).fetchone())

    async def cancel(self, identity):
        return await self._transaction(lambda connection: connection.execute("""UPDATE background_jobs
            SET cancel_requested=CASE WHEN status IN ('queued','running','cancelling') THEN TRUE ELSE cancel_requested END,
                status=CASE WHEN status='queued' THEN 'cancelled'
                WHEN status='running' THEN 'cancelling' ELSE status END,
                finished_at=CASE WHEN status='queued' THEN NOW() ELSE finished_at END
            WHERE scope=%s AND id=%s RETURNING *""", (self.settings.scope, identity)).fetchone())

    async def resume(self, identity, *, skip_uncertain):
        def resume(connection):
            row = connection.execute("SELECT * FROM background_jobs WHERE scope=%s AND id=%s FOR UPDATE",
                                     (self.settings.scope, identity)).fetchone()
            if row is None:
                return None
            checkpoint = row["checkpoint"]
            eligible = row["status"] == "interrupted" or (row["status"] == "failed" and row["kind"] == "workflow_preview")
            if not eligible or checkpoint.get("resumes", 0) >= 3:
                raise JobConflict("Only an interrupted job can be explicitly resumed, at most three times.")
            if row["kind"] == "workflow_preview":
                checkpoint["units"] = []
            else:
                units = checkpoint.get("units", [])
                if not skip_uncertain or row["kind"] != "suite" or not any(unit["state"] == "pending" for unit in units):
                    raise JobConflict("Review uncertain website changes. Only a suite with untouched tests can resume by skipping uncertain tests.")
                for unit in units:
                    if unit["state"] == "started":
                        unit.update(state="skipped_uncertain", status="unknown")
            checkpoint["resumes"] = checkpoint.get("resumes", 0) + 1
            return connection.execute("""UPDATE background_jobs SET status='queued', checkpoint=%s,
                cancel_requested=FALSE, owner_token=NULL, lease_until=NULL, finished_at=NULL,error_code=NULL
                WHERE id=%s RETURNING *""", (Jsonb(checkpoint), identity)).fetchone()
        return await self._transaction(resume)
