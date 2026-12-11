import copy
import json
import os
import uuid
import time
import math
from datetime import datetime, timezone
from pathlib import Path

import asyncpg

from backend.secrets import load_key, seal, unseal
from backend.paths import encryption_key_path


class RecordStore:
    def __init__(self, database_url=None, team_id="local"):
        self.database_url = database_url or os.getenv(
            "DATABASE_URL", "postgresql://browserqa:browserqa_local@127.0.0.1:55432/browserqa"
        )
        self.team_id = team_id
        self.pool = None
        self._runtime_connection = None

    async def initialize(self):
        pool = await self._pool()
        migration = (Path(__file__).resolve().parent / "migrations" / "001_initial.sql").read_text(encoding='utf-8')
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
        data = json.loads(value) if isinstance(value, str) else value
        if isinstance(data, dict) and '_storageGraph' not in data and data.get('_storageControls') == 'graph-v1':
            data = {key: item for key, item in data.items() if key != '_storageControls'}
            data['controls'] = copy.deepcopy([control for state in data['graph']['states'] for control in state.get('controls', [])])
        return data

    @staticmethod
    def _encode_record(kind, data):
        if kind == 'page_agent' and '_storageControls' not in data and isinstance(data.get('controls'), list):
            states = (data.get('graph') or {}).get('states')
            if isinstance(states, list) and data['controls'] == [control for state in states for control in state.get('controls', [])]:
                return {**{key: value for key, value in data.items() if key != 'controls'}, '_storageControls': 'graph-v1'}
        return data

    async def _hydrate_records(self, values, connection=None):
        if not any(isinstance(value, dict) and '_storageGraph' in value for value in values):
            return values
        from backend.session_snapshots import hydrate_snapshots
        connection = connection if connection is not None else await self._pool()
        return [self._decode(value) for value in await hydrate_snapshots(connection, self.team_id, values)]

    async def list_records(self, kind, limit):
        pool = await self._pool()
        rows = await pool.fetch(
            "SELECT data FROM records WHERE team_id=$1 AND kind=$2 ORDER BY created_at DESC,id LIMIT $3",
            self.team_id,
            kind,
            limit,
        )
        return await self._hydrate_records([self._decode(row["data"]) for row in rows], pool)

    async def ai_usage_totals(self, today):
        pool = await self._pool()
        rows = await pool.fetch("""SELECT data->>'task' AS task,data->>'model' AS model,count(*) AS requests,
            COALESCE(sum((data->>'inputTokens')::bigint),0)::bigint AS "inputTokens",
            COALESCE(sum((data->>'outputTokens')::bigint),0)::bigint AS "outputTokens",
            COALESCE(sum((data->>'budgetTokens')::bigint),0)::bigint AS "budgetTokens",
            COALESCE(sum((data->>'audioSeconds')::double precision),0) AS "audioSeconds"
            FROM records WHERE team_id=$1 AND kind='ai_usage' AND data->>'createdAt' LIKE $2
            GROUP BY data->>'task',data->>'model' ORDER BY data->>'task',data->>'model'""",
            self.team_id, today + '%')
        return [dict(row) for row in rows]

    async def page_records(self, kind, **options):
        from backend.pagination import page_records
        return await page_records(await self._pool(), self.team_id, kind, **options)

    async def test_catalog(self):
        pool = await self._pool()
        rows = await pool.fetch("""SELECT jsonb_build_object('id',data->'id','name',data->'name',
            'revision',data->'revision','category',data->'category','targetUrl',data->'targetUrl') AS data
            FROM records WHERE team_id=$1 AND kind='test' ORDER BY created_at DESC,id""", self.team_id)
        return [self._decode(row['data']) for row in rows]

    async def pinned_tests(self, revisions):
        if not revisions:
            return {}
        pool = await self._pool()
        rows = await pool.fetch("""SELECT r.test_id,r.data FROM test_revisions r
            JOIN unnest($2::text[],$3::integer[]) AS requested(id,revision)
            ON r.test_id=requested.id AND r.revision=requested.revision
            WHERE r.team_id=$1""", self.team_id, list(revisions), list(revisions.values()))
        return {row['test_id']: self._decode(row['data']) for row in rows}

    async def list_agent_summaries(self, limit=100):
        pool = await self._pool()
        rows = await pool.fetch("""SELECT jsonb_build_object(
            'id',data->'id','goal',data->'goal','targetUrl',data->'targetUrl',
            'status',data->'status','updatedAt',data->'updatedAt','createdAt',data->'createdAt',
            'agentVersion',data->'agentVersion','useSavedSession',data->'useSavedSession',
            'draftCount',CASE WHEN jsonb_typeof(data->'cases')='array' THEN jsonb_array_length(data->'cases') ELSE 0 END
            ) AS data FROM records WHERE team_id=$1 AND kind='page_agent'
            ORDER BY created_at DESC,id LIMIT $2""", self.team_id, limit)
        return [self._decode(row['data']) for row in rows]

    async def due_agent_sessions(self, now):
        pool = await self._pool()
        rows = await pool.fetch("""SELECT jsonb_build_object('id',data->'id',
            'agentVersion',data->'agentVersion','status',data->'status','retryAt',data->'retryAt',
            'providerWaitId',data->'providerWaitId','draftRefinement',data->'draftRefinement') AS data
            FROM records WHERE team_id=$1 AND kind='page_agent' AND status='waiting_for_provider'
            AND CASE WHEN jsonb_typeof(data->'retryAt')='number' THEN (data->>'retryAt')::numeric <= $2::numeric ELSE false END
            AND (data->'agentVersion' IN ('2'::jsonb,'3'::jsonb) OR data->'draftRefinement' IS NOT NULL)
            ORDER BY updated_at,id LIMIT 1000""", self.team_id, now)
        return [self._decode(row['data']) for row in rows]

    async def get_records(self, kind, record_ids):
        ids = list(dict.fromkeys(record_ids))
        if not ids:
            return {}
        pool = await self._pool()
        rows = await pool.fetch(
            "SELECT id,data FROM records WHERE team_id=$1 AND kind=$2 AND id=ANY($3::text[])",
            self.team_id, kind, ids,
        )
        values = await self._hydrate_records([self._decode(row['data']) for row in rows], pool)
        return {row['id']: value for row, value in zip(rows, values)}

    async def get_record(self, kind, record_id):
        pool = await self._pool()
        row = await pool.fetchrow(
            "SELECT data FROM records WHERE team_id=$1 AND kind=$2 AND id=$3",
            self.team_id,
            kind,
            record_id,
        )
        return (await self._hydrate_records([self._decode(row["data"])], pool))[0] if row else None

    async def _put(self, connection, kind, record_id, data):
        await connection.execute("INSERT INTO teams(id,name) VALUES($1,$1) ON CONFLICT DO NOTHING", self.team_id)
        encoded = self._encode_record(kind, data)
        if kind == 'page_agent':
            from backend.session_snapshots import encode_snapshots
            encoded = await encode_snapshots(connection, self.team_id, record_id, encoded)
        await connection.execute(
            """INSERT INTO records(team_id,kind,id,status,site_url,data,created_at)
            VALUES($1,$2,$3,$4,$5,$6::jsonb,COALESCE($7::text::timestamptz,now()))
            ON CONFLICT(team_id,kind,id) DO UPDATE SET data=EXCLUDED.data,status=EXCLUDED.status,
            site_url=EXCLUDED.site_url,updated_at=now()""",
            self.team_id, kind, record_id, data.get("status"), data.get("targetUrl"),
            json.dumps(encoded), data.get("createdAt") or data.get("savedAt"),
        )
        return data

    async def put_record(self, kind, record_id, data):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                return await self._put(connection, kind, record_id, data)

    async def delete_record(self, kind, record_id):
        pool = await self._pool()
        if kind == 'page_agent':
            async with pool.acquire() as connection:
                async with connection.transaction():
                    result = await connection.execute("DELETE FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", self.team_id, kind, record_id)
                    await connection.execute("DELETE FROM agent_snapshots WHERE team_id=$1 AND session_id=$2", self.team_id, record_id)
                    return result != 'DELETE 0'
        result = await pool.execute(
            "DELETE FROM records WHERE team_id=$1 AND kind=$2 AND id=$3", self.team_id, kind, record_id
        )
        return result != "DELETE 0"

    async def prune_caches(self, now=None, limit=500):
        now = time.time() if now is None else now
        if not math.isfinite(now) or not 1 <= limit <= 5000:
            raise ValueError('Invalid cache retention bounds.')
        pool = await self._pool()
        rows = await pool.fetch("""WITH expired AS (
            SELECT team_id,kind,id FROM records WHERE team_id=$1
            AND kind IN ('ai_cache','agent_cache','agent_model')
            AND CASE WHEN jsonb_typeof(data->'expires')='number' THEN (data->>'expires')::numeric <= $2::numeric ELSE false END
            ORDER BY updated_at,id LIMIT $3 FOR UPDATE SKIP LOCKED)
            DELETE FROM records r USING expired e WHERE r.team_id=e.team_id AND r.kind=e.kind AND r.id=e.id RETURNING r.id""",
            self.team_id, now, limit)
        return len(rows)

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
        return load_key(encryption_key_path(), hosted=bool(os.getenv("OIDC_ISSUER")))

    async def put_secret(self, record_id, value):
        encrypted = seal(value, f"{self.team_id}:{record_id}", self._secret_key())
        return await self.put_record("secret", record_id, encrypted)

    async def read_secret(self, record_id):
        encrypted = await self.get_record("secret", record_id)
        return unseal(encrypted, f"{self.team_id}:{record_id}", self._secret_key()) if encrypted else None

    async def claim_job(self, kinds=None):
        pool = await self._pool()
        async with pool.acquire() as connection:
            async with connection.transaction():
                await connection.execute("SELECT pg_advisory_xact_lock(hashtext($1))", self.team_id + ':job-scope-claim')
                row = await connection.fetchrow(
                    """SELECT c.id,c.data FROM records c WHERE c.team_id=$1 AND c.kind='job' AND c.status='queued'
                    AND ($2::text[] IS NULL OR c.data->>'kind'=ANY($2::text[]))
                    AND (c.data->>'kind' NOT IN ('scan','run','suite','page_agent') OR NOT EXISTS (
                        SELECT 1 FROM records r WHERE r.team_id=c.team_id AND (
                          (r.kind='job' AND r.status='running' AND r.data->>'kind' IN ('scan','run','suite','page_agent'))
                          OR (r.kind='page_agent' AND (
                              (r.data->>'agentVersion'='4' AND r.status IN ('running','waiting_for_user'))
                              OR ((r.data->>'uncertainAction'='true' OR r.data->>'browserLostAfterWrite'='true'
                              OR r.data->'inFlightAction' NOT IN ('null'::jsonb,'false'::jsonb)
                              OR r.data->'pendingAction' NOT IN ('null'::jsonb,'false'::jsonb))
                              AND r.data->'scopeAcknowledgement' IS DISTINCT FROM jsonb_build_object(
                                'pendingAction',r.data->'pendingAction','inFlightAction',r.data->'inFlightAction',
                                'uncertainAction',r.data->'uncertainAction','browserLostAfterWrite',r.data->'browserLostAfterWrite',
                                'actionCount',r.data->'actionCount','journalLength',
                                CASE WHEN jsonb_typeof(r.data->'journal')='array' THEN jsonb_array_length(r.data->'journal') ELSE 0 END)))
                            AND NOT (c.data->>'kind'='page_agent' AND r.id=COALESCE(c.data->>'sourceSessionId',''))))
                        AND (COALESCE(c.data->'executionScopes','["*"]'::jsonb) ? '*'
                            OR COALESCE(r.data->'executionScopes','["*"]'::jsonb) ? '*'
                            OR COALESCE(r.data->'executionScopes','["*"]'::jsonb) ?| ARRAY(
                                SELECT jsonb_array_elements_text(COALESCE(c.data->'executionScopes','["*"]'::jsonb)))) ))
                    ORDER BY c.created_at,c.id LIMIT 1 FOR UPDATE OF c SKIP LOCKED""", self.team_id, kinds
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

    async def recover_interrupted_jobs(self):
        if self._runtime_connection is None or self._runtime_connection.is_closed():
            raise RuntimeError('Recover jobs only after acquiring exclusive API runtime ownership.')
        pool = await self._pool()
        timestamp = datetime.now(timezone.utc).isoformat()
        message = 'The API runtime stopped during this job. It was not replayed. Inspect any uncertain website action before starting another run.'
        async with pool.acquire() as connection:
            async with connection.transaction():
                jobs = await connection.fetch("""UPDATE records SET status='failed',updated_at=now(),
                    data=data || jsonb_build_object('status','failed','errorMessage',$2::text,'finishedAt',$3::text)
                    WHERE team_id=$1 AND kind='job' AND status='running'
                    RETURNING data->>'sourceSessionId' AS session_id""", self.team_id, message, timestamp)
                ids = [job['session_id'] for job in jobs if job['session_id']]
                await connection.execute("""UPDATE records SET
                    status=CASE WHEN data->>'agentVersion'='4' THEN 'interrupted' ELSE 'failed' END,updated_at=now(),
                    data=data || jsonb_build_object(
                        'status',CASE WHEN data->>'agentVersion'='4' THEN 'interrupted' ELSE 'failed' END,
                        'error',$3::text,'pending',NULL,'updatedAt',$4::text)
                    WHERE team_id=$1 AND kind='page_agent' AND (status='running'
                        OR (data->>'agentVersion'='4' AND status='waiting_for_user')
                        OR (id=ANY($2::text[]) AND status='queued'))""", self.team_id, ids, message, timestamp)
                await connection.execute("DELETE FROM records WHERE team_id=$1 AND kind='agent_lease'", self.team_id)
                return len(jobs)

    async def acquire_runtime(self):
        if self._runtime_connection is not None:
            raise RuntimeError('Only one API process may own the native CLI runtime for this team.')
        pool = await self._pool()
        connection = await pool.acquire()
        try:
            acquired = await connection.fetchval('SELECT pg_try_advisory_lock(hashtext($1))', self.team_id + ':native-runtime')
            if not acquired:
                raise RuntimeError('Another API process owns this team runtime. Use one API process; internal execution workers are already bounded.')
            self._runtime_connection = connection
        except BaseException:
            await pool.release(connection)
            raise

    async def release_runtime(self):
        connection, self._runtime_connection = self._runtime_connection, None
        if connection is not None:
            try:
                if not connection.is_closed():
                    await connection.execute('SELECT pg_advisory_unlock(hashtext($1))', self.team_id + ':native-runtime')
            finally:
                await self.pool.release(connection)

    async def close(self):
        await self.release_runtime()
        if self.pool is not None:
            await self.pool.close()
            self.pool = None
