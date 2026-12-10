import os
import unittest
from core.jobs import JobConflict
from stores.hosted_binding import bind
import test_job_store_postgres as fixtures


@unittest.skipUnless(os.getenv('MIGRATION_TEST_ADMIN_DSN'), 'Isolated PostgreSQL')
class HostedBindingTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    query = fixtures.JobStorePostgresTests.query
    drop = fixtures.JobStorePostgresTests.drop

    async def test_one_team_database_binding_is_explicit_immutable_and_rejects_existing_data(self):
        with self.assertRaises(Exception): await self.store._transaction(lambda connection: bind(connection, 'one', 'not-this-database'))
        await self.store._transaction(lambda connection: bind(connection, 'one', self.database))
        await self.store._transaction(lambda connection: bind(connection, 'one', self.database))
        with self.assertRaises(Exception): await self.store._transaction(lambda connection: bind(connection, 'other', self.database))
        self.assertEqual((await self.query('SELECT team_id FROM hosted_database_binding'))[0][0], 'one')
        await self.query('DELETE FROM hosted_database_binding')
        await self.query("INSERT INTO tests(id,name,instruction) VALUES (gen_random_uuid(),'Private','Private')")
        with self.assertRaises(Exception): await self.store._transaction(lambda connection: bind(connection, 'other', self.database))
        self.assertEqual(await self.query('SELECT team_id FROM hosted_database_binding'), [])
