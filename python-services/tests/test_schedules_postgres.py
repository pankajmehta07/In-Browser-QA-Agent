import asyncio
import os
import unittest
import uuid
from unittest.mock import AsyncMock, patch
from psycopg.types.json import Jsonb
from core.jobs import JobConflict, JobSettings
from core.job_worker import Worker
from stores.schedule_store import ScheduleStore
import test_job_store_postgres as fixtures


@unittest.skipUnless(os.getenv('MIGRATION_TEST_ADMIN_DSN'), 'Isolated PostgreSQL')
class SchedulePostgresTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    drop = fixtures.JobStorePostgresTests.drop
    query = fixtures.JobStorePostgresTests.query

    async def prepare(self, control='Catalog'):
        from core.schedules import ScheduleRequest
        identity = uuid.uuid4()
        def insert(connection):
            connection.execute('INSERT INTO tests(id,name,instruction,plan) VALUES (%s,%s,%s,%s)',
                (identity, 'Scheduled heading', 'Check heading', Jsonb({'schema_version': 2, 'steps': [{'action': 'check_visible', 'target': control}]})))
        await self.store._transaction(insert)
        schedules = ScheduleStore(self.store.settings)
        body = ScheduleRequest.model_validate({'tests': [{'test_id': str(identity), 'revision': 1}], 'confirmRepeatedExecution': True})
        return schedules, body

    async def due(self):
        await self.query("UPDATE suite_schedules SET next_at=NOW()-INTERVAL '1 minute'")

    async def test_creation_and_concurrent_ticks_are_scoped_atomic_and_no_catchup_burst(self):
        schedules, body = await self.prepare()
        source = await schedules.create(body, 'schedule-one', fixtures.TARGET)
        self.assertEqual((await schedules.create(body, 'schedule-one', fixtures.TARGET))['id'], source['id'])
        with self.assertRaises(JobConflict): await schedules.create(body.model_copy(update={'maxRuns': 2}), 'schedule-one', fixtures.TARGET)
        await self.due()
        await asyncio.gather(*[schedules.tick(fixtures.TARGET) for _ in range(5)])
        self.assertEqual((await self.query('SELECT count(*) FROM background_jobs'))[0][0], 1)
        row = (await schedules.list())[0]
        self.assertEqual(row['run_count'], 1)
        self.assertEqual(await ScheduleStore(JobSettings('other')).list(), [])
        self.assertTrue((await self.query('SELECT next_at>NOW() FROM suite_schedules'))[0][0])

    @unittest.skipUnless(os.getenv('RUN_PLAN_BROWSER_TESTS') == '1', 'Owned browser fixture')
    async def test_due_occurrence_runs_real_chromium_and_preserves_schedule_provenance(self):
        from http.server import ThreadingHTTPServer
        from threading import Thread
        import test_saved_plan_browser as browser_fixtures
        server = ThreadingHTTPServer(('127.0.0.1', 0), browser_fixtures.FixtureHandler)
        thread = Thread(target=server.serve_forever, daemon=True); thread.start()
        def close(): server.shutdown(); server.server_close(); thread.join()
        self.addCleanup(close)
        target = f'http://127.0.0.1:{server.server_port}/'
        schedules, body = await self.prepare('Plan fixture')
        source = await schedules.create(body, 'real-browser', target); await self.due(); await schedules.tick(target)
        saved = AsyncMock(return_value={'id': str(uuid.uuid4())})
        with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'ENABLE_SAVED_PLAN_RUNS': 'true', 'TARGET_APP_URL': target, 'QA_HEADLESS': 'true', 'QA_SLOW_MO': '0'}), \
             patch('core.saved_plan.save_run', saved):
            await Worker(self.store).run_once()
        saved.assert_awaited_once()
        result = saved.call_args.args[0]['result']
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['background_job']['schedule']['id'], str(source['id']))

    async def test_cancellation_between_steps_blocks_the_next_checkpoint(self):
        from core.job_control import checkpoint
        schedules, body = await self.prepare()
        source = await schedules.create(body, 'source', fixtures.TARGET); await self.due(); await schedules.tick(fixtures.TARGET)
        after_cancel = []
        async def execute(*args):
            await schedules.cancel(source['id'])
            await checkpoint(phase='test', step=2, action='click')
            after_cancel.append('would_dispatch')
        with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'ENABLE_SAVED_PLAN_RUNS': 'true', 'TARGET_APP_URL': fixtures.TARGET}), \
             patch('core.job_worker.execute_prepared_plan', execute):
            await Worker(self.store).run_once()
        self.assertFalse(after_cancel)
        self.assertEqual((await self.query('SELECT status FROM background_jobs'))[0][0], 'cancelled')

    async def test_interrupted_occurrence_pauses_instead_of_repeating(self):
        schedules, body = await self.prepare()
        await schedules.create(body, 'source', fixtures.TARGET); await self.due(); await schedules.tick(fixtures.TARGET)
        await self.query("UPDATE background_jobs SET status='interrupted'")
        await self.due(); await schedules.tick(fixtures.TARGET)
        self.assertEqual((await schedules.list())[0]['reason'], 'previous_occurrence_needs_review')
        self.assertEqual((await self.query('SELECT count(*) FROM background_jobs'))[0][0], 1)

    async def test_saved_sessions_are_not_silently_used_by_schedules(self):
        schedules, body = await self.prepare()
        await self.query("UPDATE tests SET configuration='{\"use_saved_session\":true}'::jsonb")
        current = body.model_dump(mode='json'); current['tests'][0]['revision'] = 2
        from core.schedules import ScheduleRequest
        with self.assertRaises(JobConflict):
            await schedules.create(ScheduleRequest.model_validate(current), 'source', fixtures.TARGET)
        self.assertEqual(await schedules.list(), [])

    async def test_cancelled_expired_changed_target_and_changed_revision_prevent_dispatch(self):
        for condition in ('cancel', 'expire', 'target', 'revision'):
            with self.subTest(condition=condition):
                await self.query('DELETE FROM suite_schedules'); await self.query('DELETE FROM background_jobs')
                schedules, body = await self.prepare()
                source = await schedules.create(body, 'source', fixtures.TARGET); await self.due(); await schedules.tick(fixtures.TARGET)
                if condition == 'cancel': await schedules.cancel(source['id'])
                elif condition == 'expire': await self.query("UPDATE suite_schedules SET expires_at=NOW()-INTERVAL '1 second'")
                elif condition == 'revision': await self.query("UPDATE tests SET name='Changed'")
                target = 'https://other.example/' if condition == 'target' else fixtures.TARGET
                execute = AsyncMock()
                with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'ENABLE_SAVED_PLAN_RUNS': 'true', 'TARGET_APP_URL': target}), \
                     patch('core.job_worker.execute_prepared_plan', execute):
                    await Worker(self.store).run_once()
                execute.assert_not_awaited()

    async def test_worker_executes_pinned_snapshot_and_completed_limit_stops_further_runs(self):
        schedules, body = await self.prepare()
        body = body.model_copy(update={'maxRuns': 1})
        await schedules.create(body, 'source', fixtures.TARGET); await self.due(); await schedules.tick(fixtures.TARGET)
        execute = AsyncMock(return_value={'saved_run_id': str(uuid.uuid4()), 'status': 'passed'})
        with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'ENABLE_SAVED_PLAN_RUNS': 'true', 'TARGET_APP_URL': fixtures.TARGET}), \
             patch('core.job_worker.execute_prepared_plan', execute):
            await Worker(self.store).run_once()
        execute.assert_awaited_once()
        self.assertEqual(execute.call_args.args[0].revision, 1)
        await self.due(); await schedules.tick(fixtures.TARGET)
        self.assertFalse((await schedules.list())[0]['enabled'])
        self.assertEqual((await self.query('SELECT count(*) FROM background_jobs'))[0][0], 1)
