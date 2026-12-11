import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import asyncpg

from backend.secrets import load_key, seal, unseal


class RecordStore:
    def __init__(self, database_url=None, team_id="local"):
        self.database_url = database_url or os.getenv(
            "DATABASE_URL", "postgresql://browserqa:browserqa_local@127.0.0.1:55432/browserqa"
        )
        self.team_id = team_id
        self.pool = None

    async def initialize(self):
        pool = await self._pool()
        migration = (Path(__file__).resolve().parent.parent / "server" / "migrations" / "001_initial.sql").read_text()
        async with pool.acquire() as connection:
            await connection.execute("SELECT pg_advisory_lock(845923)")
            try:
                await connection.execute(migration)
                await connection.execute(
                    "INSERT INTO teams(id,name) VALUES($1,$2) ON CONFLICT DO NOTHING",
                    self.team_id, "BrowserQA",
                )
            finally:
                await connection.execute("SELECT pg_advisory_unlock(845923)")

    async def _pool(self):
        if self.pool is None:
            self.pool = await asyncpg.create_pool(self.database_url, min_size=1, max_size=5)
        return self.pool

    @staticmethod
    def _decode(value):
        return json.loads(value) if isinstance(value, str) else value

    async def list_records(self, kind, limit):
        pool = await self._pool()
        rows = await pool.fetch(
            "SELECT data FROM records WHERE team_id=$1 AND kind=$2 ORDER BY created_at DESC,id LIMIT $3",
            self.team_id,
            kind,
            limit,
        )
        return [self._decode(row["data"]) for row in rows]

    async def get_record(self, kind, record_id):
        pool = await self._pool()
        row = await pool.fetchrow(
            "SELECT data FROM records WHERE team_id=$1 AND kind=$2 AND id=$3",
            self.team_id,
            kind,
            record_id,
        )
        return self._decode(row["data"]) if row else None

    async def _put(self, connection, kind, record_id, data):
        await connection.execute("INSERT INTO teams(id,name) VALUES($1,$1) ON CONFLICT DO NOTHING", self.team_id)
        await connection.execute(
            """INSERT INTO records(team_id,kind,id,status,site_url,data,created_at)
            VALUES($1,$2,$3,$4,$5,$6::jsonb,COALESCE($7::text::timestamptz,now()))
            ON CONFLICT(team_id,kind,id) DO UPDATE SET data=EXCLUDED.data,status=EXCLUDED.status,
            site_url=EXCLUDED.site_url,updated_at=now()""",
            self.team_id, kind, record_id, data.get("status"), data.get("targetUrl"),
            json.dumps(data), data.get("createdAt") or data.get("savedAt"),
        )
        return data

    async def put_record(self, kind, record_id, data):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                return await self._put(connection, kind, record_id, data)

    async def delete_record(self, kind, record_id):
        pool = await self._pool()
        result = await pool.execute(
            "DELETE FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", self.team_id, kind, record_id
        )
        return result != "DELETE 0"

    async def delete_tests(self, test_ids):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                rows = await connection.fetch(
                    "SELECT id FROM records WHERE team_id=$1 AND kind='test' AND id=ANY($2::text[]) FOR UPDATE",
                    self.team_id, test_ids,
                )
                deleted_ids = {row["id"] for row in rows}
                if deleted_ids:
                    ids = list(deleted_ids)
                    await connection.execute(
                        "DELETE FROM test_revisions WHERE team_id=$1 AND test_id=ANY($2::text[])", self.team_id, ids,
                    )
                    await connection.execute(
                        "DELETE FROM records WHERE team_id=$1 AND kind='test' AND id=ANY($2::text[])", self.team_id, ids,
                    )
                return [test_id for test_id in test_ids if test_id in deleted_ids]

    async def save_test(self, data):
        timestamp = datetime.now(timezone.utc).isoformat()
        saved = {**data, "id": str(uuid.uuid4()), "revision": 1, "createdAt": timestamp, "updatedAt": timestamp}
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await self._put(connection, "test", saved["id"], saved)
                await connection.execute(
                    "INSERT INTO test_revisions(team_id,test_id,revision,data) VALUES($1,$2,1,$3::jsonb)",
                    self.team_id, saved["id"], json.dumps(saved),
                )
        return saved

    async def update_test(self, test_id, changes, expected_revision=None):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    "SELECT data FROM records WHERE team_id=$1 AND kind='test' AND id=$2 FOR UPDATE", self.team_id, test_id
                )
                if row is None:
                    return None
                old = self._decode(row["data"])
                if expected_revision is not None and expected_revision != old.get("revision"):
                    raise ValueError("REVISION_CONFLICT")
                saved = {**old, **changes, "id": test_id, "createdAt": old["createdAt"],
                         "updatedAt": datetime.now(timezone.utc).isoformat(), "revision": old.get("revision", 1) + 1}
                await self._put(connection, "test", test_id, saved)
                await connection.execute(
                    "INSERT INTO test_revisions(team_id,test_id,revision,data) VALUES($1,$2,$3,$4::jsonb)",
                    self.team_id, test_id, saved["revision"], json.dumps(saved),
                )
                return saved

    async def save_run(self, result):
        def executions(value):
            if value.get("type") == "suite" and isinstance(value.get("tests"), list):
                return [item for test in value["tests"] for item in executions(test.get("result") or test)]
            if value.get("runs"):
                return [item for run in value["runs"] for item in executions(run)]
            return [value]

        runs = executions(result)
        metrics = {"totalExecutions": len(runs), "passedExecutions": 0, "failedExecutions": 0,
                   "flakyExecutions": 0, "healedExecutions": 0}
        for run in runs:
            key = {"passed": "passedExecutions", "failed": "failedExecutions", "flaky": "flakyExecutions"}.get(run.get("status"))
            if key:
                metrics[key] += 1
            if run.get("wasHealed") or any(step.get("wasHealed") for step in run.get("steps", [])):
                metrics["healedExecutions"] += 1
        saved = {"id": str(uuid.uuid4()), "savedAt": datetime.now(timezone.utc).isoformat(),
                 "status": result.get("status"), "targetUrl": result.get("targetUrl"),
                 "durationMs": result.get("durationMs"), "runCount": len(runs),
                 "healedCount": sum(1 for run in runs for step in run.get("steps", []) if step.get("wasHealed")),
                 "wasHealed": metrics["healedExecutions"] > 0, "metrics": metrics, "result": result}
        await self.put_record("run", saved["id"], saved)
        return saved

    async def list_test_revisions(self, test_id):
        pool = await self._pool()
        rows = await pool.fetch(
            "SELECT data FROM test_revisions WHERE team_id=$1 AND test_id=$2 ORDER BY revision DESC",
            self.team_id, test_id,
        )
        return [self._decode(row["data"]) for row in rows]

    async def run_metrics(self):
        keys = ("totalExecutions", "passedExecutions", "failedExecutions", "flakyExecutions", "healedExecutions")
        columns = ", ".join(
            f"COALESCE(SUM((data->'metrics'->>'{key}')::bigint),0) AS \"{key}\"" for key in keys
        )
        pool = await self._pool()
        row = await pool.fetchrow(
            f"SELECT {columns} FROM records WHERE team_id=$1 AND kind='run'", self.team_id
        )
        offset = await self.get_record("legacy_metrics", "offset") or {}
        return {key: int(row[key]) + int(offset.get(key, 0)) for key in keys}

    async def list_members(self):
        pool = await self._pool()
        rows = await pool.fetch(
            "SELECT subject,email,role FROM members WHERE team_id=$1 ORDER BY email", self.team_id
        )
        return [dict(row) for row in rows]

    async def upsert_member(self, email, role):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    "INSERT INTO teams(id,name) VALUES($1,$1) ON CONFLICT DO NOTHING", self.team_id
                )
                row = await connection.fetchrow(
                    """INSERT INTO members(team_id,subject,email,role) VALUES($1,$2,$3,$4)
                    ON CONFLICT(team_id,subject) DO UPDATE SET role=EXCLUDED.role
                    RETURNING subject,email,role""",
                    self.team_id, f"invite:{email}", email, role,
                )
        return dict(row)

    async def delete_member(self, subject):
        pool = await self._pool()
        result = await pool.execute(
            "DELETE FROM members WHERE team_id=$1 AND subject=$2 AND role<>'owner'",
            self.team_id, subject,
        )
        return result != "DELETE 0"

    def _secret_key(self):
        root = Path(__file__).resolve().parent.parent
        return load_key(root / "server" / "data" / "encryption.key", hosted=bool(os.getenv("OIDC_ISSUER")))

    async def put_secret(self, record_id, value):
        encrypted = seal(value, f"{self.team_id}:{record_id}", self._secret_key())
        return await self.put_record("secret", record_id, encrypted)

    async def read_secret(self, record_id):
        encrypted = await self.get_record("secret", record_id)
        return unseal(encrypted, f"{self.team_id}:{record_id}", self._secret_key()) if encrypted else None

    async def claim_job(self):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                row = await connection.fetchrow(
                    """SELECT id,data FROM records WHERE team_id=$1 AND kind='job' AND status='queued'
                    ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""", self.team_id
                )
                if not row:
                    return None
                record = {**self._decode(row["data"]), "status": "running",
                          "startedAt": datetime.now(timezone.utc).isoformat()}
                await self._put(connection, "job", row["id"], record)
                return record

    async def create_job(self, record, input_data):
        job_id = record["id"]
        secret_id = f"job:{job_id}"
        encrypted = seal(input_data, f"{self.team_id}:{secret_id}", self._secret_key())
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute(
                    "SELECT pg_advisory_xact_lock(hashtext($1))", f"{self.team_id}:{job_id}"
                )
                row = await connection.fetchrow(
                    "SELECT data FROM records WHERE team_id=$1 AND kind='job' AND id=$2",
                    self.team_id, job_id,
                )
                if row:
                    return self._decode(row["data"])
                await self._put(connection, "secret", secret_id, encrypted)
                await self._put(connection, "job", job_id, record)
                return record

    async def close(self):
        if self.pool is not None:
            await self.pool.close()
            self.pool = None
