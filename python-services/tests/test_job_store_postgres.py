"""Queue races and recovery in isolated PostgreSQL databases only."""

import asyncio
import os
import unittest
import uuid
from unittest.mock import AsyncMock, patch

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from core.jobs import JobSettings, JobConflict, JobStorageError
from core.job_worker import Worker
from stores.job_store import JobStore
from stores.migrations import migrate


TARGET = "https://staging.example/"


def payload(count=1):
    units = []
    for i in range(count):
        units.append({"test_id": f"00000000-0000-0000-0000-{i+1:012d}", "revision": i + 1,
            "snapshot": {"name": "Pinned", "instruction": "Reviewed", "configuration": {}, "reruns": 1,
                "plan": {"schema_version": 2, "steps": [{"action": "click", "target": "Save"}]}}})
    return {"version": 1, "target": TARGET, "units": units}


@unittest.skipUnless(os.getenv("MIGRATION_TEST_ADMIN_DSN"), "Requires isolated PostgreSQL admin DSN")
class JobStorePostgresTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.database = "qa_job_test_" + uuid.uuid4().hex
        self.dsn = make_conninfo(os.environ["MIGRATION_TEST_ADMIN_DSN"], dbname=self.database)
        def create():
            with psycopg.connect(os.environ["MIGRATION_TEST_ADMIN_DSN"], autocommit=True) as connection:
                connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database)))
        await asyncio.to_thread(create)
        self.addAsyncCleanup(self.drop)
        def migration():
            async def apply():
                async with await psycopg.AsyncConnection.connect(self.dsn, autocommit=True) as connection:
                    await migrate(connection, apply=True)
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(apply())
        await asyncio.to_thread(migration)
        self.patch = patch("stores.job_store._build_conninfo", return_value=self.dsn)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.store = JobStore(JobSettings("service", 30, 1))

    async def drop(self):
        def remove():
            with psycopg.connect(os.environ["MIGRATION_TEST_ADMIN_DSN"], autocommit=True) as connection:
                connection.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(self.database)))
        await asyncio.to_thread(remove)

    async def query(self, query):
        def execute():
            with psycopg.connect(self.dsn) as connection:
                cursor = connection.execute(query)
                return cursor.fetchall() if cursor.description else []
        return await asyncio.to_thread(execute)

    async def test_concurrent_duplicate_submissions_create_one_durable_job(self):
        rows = await asyncio.gather(*[self.store.enqueue("same-key", "a" * 64, "run", payload()) for _ in range(10)])
        self.assertEqual(len({row["id"] for row in rows}), 1)
        self.assertEqual((await self.query("SELECT count(*) FROM background_jobs"))[0][0], 1)
        with self.assertRaises(JobConflict):
            await self.store.enqueue("same-key", "b" * 64, "run", payload())
        self.assertEqual((await JobStore(self.store.settings).find_key("same-key"))["id"], rows[0]["id"])

    async def test_concurrent_claims_lease_fencing_and_one_active_job_per_scope(self):
        await self.store.enqueue("one", "a" * 64, "run", payload())
        await self.store.enqueue("two", "b" * 64, "run", payload())
        claims = await asyncio.gather(*[self.store.claim() for _ in range(10)])
        active = [row for row in claims if row]
        self.assertEqual(len(active), 1)
        row = active[0]
        stranger = uuid.uuid4()
        self.assertIsNone(await self.store.pulse(row["id"], stranger))
        self.assertIsNone(await self.store.progress(row["id"], stranger, {}))
        self.assertIsNone(await self.store.finish(row["id"], stranger, "completed"))
        self.assertIsNotNone(await self.store.finish(row["id"], row["owner_token"], "completed"))
        self.assertIsNone(await self.store.finish(row["id"], row["owner_token"], "completed"))
        self.assertIsNotNone(await self.store.claim())

    async def test_expired_worker_is_interrupted_never_requeued_or_resurrected(self):
        await self.store.enqueue("one", "a" * 64, "run", payload())
        row = await self.store.claim()
        row["checkpoint"]["units"][0]["state"] = "started"
        await self.store.progress(row["id"], row["owner_token"], row["checkpoint"])
        await self.query("UPDATE background_jobs SET lease_until=NOW()-INTERVAL '1 second'")
        self.assertEqual(await self.store.recover(), 1)
        self.assertIsNone(await self.store.claim())
        self.assertIsNone(await self.store.pulse(row["id"], row["owner_token"]))
        self.assertIsNone(await self.store.progress(row["id"], row["owner_token"], {}))
        self.assertEqual((await self.store.get(row["id"]))["status"], "interrupted")
        with self.assertRaises(JobConflict):
            await self.store.resume(row["id"], skip_uncertain=True)

    async def test_suite_resume_skips_uncertain_test_and_executes_only_untouched_pinned_revision(self):
        await self.store.enqueue("suite", "a" * 64, "suite", payload(2))
        row = await self.store.claim()
        row["checkpoint"]["units"][0]["state"] = "started"
        await self.store.progress(row["id"], row["owner_token"], row["checkpoint"])
        await self.query("UPDATE background_jobs SET lease_until=NOW()-INTERVAL '1 second'")
        await self.store.recover()
        with self.assertRaises(JobConflict):
            await self.store.resume(row["id"], skip_uncertain=False)
        await self.store.resume(row["id"], skip_uncertain=True)
        with patch.dict(os.environ, {"TARGET_APP_URL": TARGET, "ENABLE_SAVED_PLAN_RUNS": "true", "QA_HEADLESS": "true", "QA_SLOW_MO": "0"}), \
             patch("core.job_worker.execute_prepared_plan", new_callable=AsyncMock,
                   return_value={"status": "passed", "saved_run_id": "persisted-result"}) as execute:
            await Worker(self.store).run_once()
        self.assertEqual(execute.await_count, 1)
        self.assertEqual(execute.await_args.args[0].revision, 2)
        result = (await self.store.get(row["id"]))["result"]
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["tests"][0]["state"], "skipped_uncertain")

    async def test_queued_and_running_cancellation_and_completed_result_checkpoint(self):
        queued = await self.store.enqueue("queued", "a" * 64, "run", payload())
        self.assertEqual((await self.store.cancel(queued["id"]))["status"], "cancelled")
        self.assertIsNone(await self.store.claim())
        await self.store.enqueue("running", "b" * 64, "run", payload())
        row = await self.store.claim()
        self.assertEqual((await self.store.cancel(row["id"]))["status"], "cancelling")
        self.assertTrue((await self.store.pulse(row["id"], row["owner_token"]))["cancel_requested"])
        self.assertIsNone(await self.store.progress(row["id"], row["owner_token"], {}))
        self.assertIsNotNone(await self.store.progress(row["id"], row["owner_token"], {"saved_run_id": "known"}, allow_cancelling=True))
        self.assertEqual((await self.store.finish(row["id"], row["owner_token"], "completed"))["status"], "cancelled")

    async def test_terminal_cancel_is_idempotent_and_scope_does_not_leak_records(self):
        await self.store.enqueue("one", "a" * 64, "run", payload())
        row = await self.store.claim()
        await self.store.finish(row["id"], row["owner_token"], "completed")
        result = await self.store.cancel(row["id"])
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["cancel_requested"])
        other = JobStore(JobSettings("other", 30, 1))
        self.assertIsNone(await other.get(row["id"]))
        self.assertIsNone(await other.cancel(row["id"]))
        self.assertEqual(await other.list(), [])

    async def test_read_only_failure_can_resume_explicitly_but_retry_count_is_bounded(self):
        await self.store.enqueue("preview", "a" * 64, "workflow_preview", {"target": TARGET, "units": []})
        row = await self.store.claim()
        for attempt in range(3):
            await self.store.finish(row["id"], row["owner_token"], "failed", error_code="ai_rate_limit")
            await self.store.resume(row["id"], skip_uncertain=False)
            row = await self.store.claim()
        await self.store.finish(row["id"], row["owner_token"], "failed")
        with self.assertRaises(JobConflict):
            await self.store.resume(row["id"], skip_uncertain=False)

    async def test_storage_failure_has_safe_diagnostics_without_sql_or_payload(self):
        await self.query("DROP TABLE suite_schedules, agent_messages, agent_publications, agent_ai_reservations, agent_transitions, agent_observations, agent_sessions, site_scans, background_jobs")
        with self.assertRaises(JobStorageError) as error:
            await self.store.find_key("private-request-value")
        self.assertNotIn("SELECT", str(error.exception))
        self.assertNotIn("private-request-value", str(error.exception))
