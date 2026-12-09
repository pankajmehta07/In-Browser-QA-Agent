import base64
import json
import os
import unittest
from core.jobs import JobConflict, JobSettings
from core.reviewed_imports import decode_preview
from stores.reviewed_import_store import ReviewedImportStore
from test_import_preview import bundle, record, TEST_ID, RUN_ID
import test_job_store_postgres as fixtures


@unittest.skipUnless(os.getenv('MIGRATION_TEST_ADMIN_DSN'), 'Isolated PostgreSQL')
class ReviewedImportPostgresTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    query = fixtures.JobStorePostgresTests.query
    drop = fixtures.JobStorePostgresTests.drop

    async def prepare(self, *records):
        report = decode_preview(base64.b64encode(json.dumps(bundle(*records)).encode()).decode(), 'legacy', 'local')
        store = ReviewedImportStore(self.store.settings)
        staged = await store.stage(report)
        return store, staged, report

    async def test_selected_rows_only_idempotent_and_scoped_without_execution(self):
        store, staged, report = await self.prepare(record(), record(id=RUN_ID, name='Other'))
        with self.assertRaises(JobConflict): await ReviewedImportStore(JobSettings('other')).apply(staged['id'], report['digest'], [0])
        first = await store.apply(staged['id'], report['digest'], [0])
        second = await store.apply(staged['id'], report['digest'], [0])
        self.assertEqual(first[0]['id'], TEST_ID); self.assertTrue(second[0]['alreadyImported'])
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 1)
        self.assertEqual((await self.query('SELECT count(*) FROM background_jobs'))[0][0], 0)
        self.assertEqual((await self.query('SELECT count(*) FROM reviewed_import_items'))[0][0], 1)

    async def test_collision_rolls_back_entire_selection_and_expiry_blocks_new_rows(self):
        store, staged, report = await self.prepare(record(), record(id=RUN_ID, name='Other'))
        await store.apply(staged['id'], report['digest'], [1])
        with self.assertRaises(JobConflict): await store.apply(staged['id'], '0' * 64, [0])
        await self.query("UPDATE reviewed_import_previews SET expires_at=NOW()-INTERVAL '1 second'")
        with self.assertRaises(JobConflict): await store.apply(staged['id'], report['digest'], [0])
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 1)

    async def test_preserves_original_history_archive_and_collision_rolls_back_other_inserts(self):
        source = bundle(record(name='Current', revision=2), revisions=[
            {'team_id': 'local', 'test_id': TEST_ID, 'revision': 1, 'data': record(name='Original', revision=1)['data']},
            {'team_id': 'local', 'test_id': TEST_ID, 'revision': 2, 'data': record(name='Current', revision=2)['data']}])
        report = decode_preview(base64.b64encode(json.dumps(source).encode()).decode(), 'legacy', 'local')
        store = ReviewedImportStore(self.store.settings); staged = await store.stage(report)
        await store.apply(staged['id'], report['digest'], [0])
        history = (await self.query('SELECT source_history FROM reviewed_import_items'))[0][0]
        self.assertEqual([row['name'] for row in history], ['Original', 'Current'])
        self.assertEqual((await self.query('SELECT revision FROM tests'))[0][0], 1)
        other_store, other, other_report = await self.prepare(record(id=RUN_ID, name='New'), record(name='Collision'))
        with self.assertRaises(JobConflict): await other_store.apply(other['id'], other_report['digest'], [0, 1])
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 1)
