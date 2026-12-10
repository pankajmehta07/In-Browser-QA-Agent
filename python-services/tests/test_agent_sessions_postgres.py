import os
import copy
import unittest
import uuid
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from core.agent_sessions import CreateSession, initial_session, public_session
from core.agent_contracts import AgentOptions
from core.job_worker import Worker
from core.jobs import JobConflict, JobSettings
from stores.agent_store import AgentStore
import test_job_store_postgres as fixtures


class SessionContractTests(unittest.TestCase):
    def test_provider_consent_and_unsupported_authorization_fail_closed(self):
        for body in ({'goal': 'Test search', 'mode': 'llm', 'confirmPageRead': True},
                     {'goal': 'Test search', 'mode': 'legacy', 'confirmPageRead': False},
                     {'goal': 'Test search', 'confirmPageRead': True, 'options': {'readPostPaths': ['/query']}},
                     {'goal': 'Test search', 'confirmPageRead': True, 'options': {'screenshotConsent': True}}):
            with self.assertRaises(ValueError): CreateSession.model_validate(body)

    def test_public_session_omits_private_observations_and_navigation_secrets(self):
        data = initial_session(CreateSession(goal='Test search', confirmPageRead=True), 'https://staging.example/?token=secret')
        data['graph']['states'].append({'id': 'a', 'url': 'https://staging.example/',
            'navigationUrl': 'https://staging.example/?token=secret', 'rawName': 'private',
            'controls': [{'id': 'b', 'rawName': 'private', 'selector': '#private'}]})
        result = public_session({'id': uuid.uuid4(), 'data': data, 'revision': 1,
                                 'budget_tokens': 0, 'explorer_tokens': 0, 'job_status': 'queued'})
        self.assertNotIn('secret', str(result))
        self.assertNotIn('private', str(result))


@unittest.skipUnless(os.getenv('MIGRATION_TEST_ADMIN_DSN'), 'Isolated PostgreSQL only')
class AgentStoreTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    drop = fixtures.JobStorePostgresTests.drop
    query = fixtures.JobStorePostgresTests.query

    async def create(self):
        sessions = AgentStore(self.store.settings)
        data = initial_session(CreateSession(goal='Test search', confirmPageRead=True), fixtures.TARGET)
        await sessions.create('agent-one', data, fixtures.TARGET)
        job = await self.store.claim()
        return sessions, job, await sessions.get(job['id'])

    async def test_atomic_admission_and_fenced_immutable_observations(self):
        sessions, job, row = await self.create()
        data = row['data']
        observation = {'id': 'a' * 24, 'structuralKey': 'b' * 24, 'controls': [], 'url': fixtures.TARGET, 'path': []}
        data['graph']['states'].append(observation)
        self.assertIsNone(await sessions.save(job, data, row['revision'], owner=uuid.uuid4()))
        saved = await sessions.save(job, data, row['revision'])
        self.assertEqual(saved['revision'], 2)
        data['graph']['states'][0]['controls'].append({'id': 'changed'})
        with self.assertRaises(JobConflict): await sessions.save(job, data, 2)
        self.assertIsNone(await AgentStore(JobSettings('other')).get(job['id']))
        await self.store.cancel(job['id'])
        self.assertIsNone(await sessions.save(job, row['data'], 2))

    async def test_edges_require_persisted_destinations_and_resumes_require_acknowledgment(self):
        sessions, job, row = await self.create()
        row['data']['graph']['edges'].append({'from': 'missing', 'to': 'missing', 'action': {}})
        with self.assertRaises(JobConflict): await sessions.save(job, row['data'], 1)
        row = await sessions.get(job['id'])
        row['data']['journal'] = {'status': 'dispatched', 'action': 'click'}
        await sessions.save(job, row['data'], 1)
        await self.store.finish(job['id'], job['owner_token'], 'interrupted')
        with self.assertRaises(JobConflict): await sessions.resume(job['id'], acknowledge=False)
        resumed = await sessions.resume(job['id'], acknowledge=True)
        self.assertEqual(resumed['job_status'], 'queued')
        self.assertEqual(resumed['data']['acknowledgedActions'], 1)
        self.assertEqual(resumed['data']['actionCount'], 0)
        self.assertEqual((await self.query('SELECT count(*) FROM background_jobs'))[0][0], 1)

    async def test_idempotency_conflicts_do_not_create_orphan_conversations(self):
        sessions, job, row = await self.create()
        same = await sessions.create('agent-one', initial_session(CreateSession(goal='Test search', confirmPageRead=True), fixtures.TARGET), fixtures.TARGET)
        self.assertEqual(same['id'], job['id'])
        changed = initial_session(CreateSession(goal='Another goal', confirmPageRead=True), fixtures.TARGET)
        with self.assertRaises(JobConflict): await sessions.create('agent-one', changed, fixtures.TARGET)
        self.assertEqual((await self.query('SELECT count(*) FROM agent_sessions'))[0][0], 1)

    @unittest.skipUnless(os.getenv('RUN_PLAN_BROWSER_TESTS') == '1', 'Owned Chromium fixture')
    async def test_real_worker_persists_browser_journey_and_zero_write_drafts(self):
        from test_agent_observer import Handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.reads, server.writes = [], []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        target = f'http://127.0.0.1:{server.server_port}/'
        with patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': target,
                                    'AGENT_ALLOW_LOOPBACK': 'true', 'TARGET_APP_URL': target}):
            sessions = AgentStore(self.store.settings)
            created = await sessions.create('owned-browser', initial_session(CreateSession(goal='Test Results',
                confirmPageRead=True, options=AgentOptions(maxDepth=1, maxActions=4)), target), target)
            self.assertTrue(await Worker(self.store).run_once())
            fresh = await sessions.get(created['id'])
        self.assertEqual(fresh['job_status'], 'completed')
        self.assertEqual(fresh['data']['status'], 'completed')
        self.assertEqual(fresh['budget_tokens'], 0)
        self.assertEqual(fresh['data']['actionCount'], 2)
        self.assertTrue(fresh['data']['cases'])
        self.assertEqual((await self.query('SELECT count(*) FROM agent_transitions'))[0][0], 1)
        self.assertEqual(server.writes, [])
        case_id = fresh['data']['cases'][0]['id']
        with patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': target,
                                    'AGENT_ALLOW_LOOPBACK': 'true', 'TARGET_APP_URL': target}):
            trial = await sessions.trial(created['id'], case_id, fresh['revision'], 'owned-trial', target)
            duplicate = await sessions.trial(created['id'], case_id, fresh['revision'], 'owned-trial', target)
            self.assertEqual(trial['id'], duplicate['id'])
            self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 0)
            self.assertTrue(await Worker(self.store).run_once())
            result = await sessions.get(trial['id'])
        self.assertEqual(result['data']['trialResult']['status'], 'passed')
        self.assertFalse(result['data']['trialResult']['applicationBugConfirmed'])
        self.assertTrue(result['data']['cases'][0]['executed'])
        self.assertFalse((await sessions.get(created['id']))['data']['cases'][0]['executed'])
        self.assertEqual(len(await sessions.trials(created['id'])), 1)
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 0)
        self.assertEqual(server.writes, [])
        with self.assertRaises(JobConflict): await sessions.resume(trial['id'], acknowledge=True)
        hypothetical = copy.deepcopy(fresh['data']['cases'][0]['draft'])
        hypothetical.update(expectationSource='hypothesis', expected='The heading is different from the observed heading.')
        hypothetical['assertions'][0].update(action='check_text', value='Not the catalog')
        edited = await sessions.edit_case(created['id'], case_id, fresh['revision'], hypothetical)
        with patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': target,
                                    'AGENT_ALLOW_LOOPBACK': 'true', 'TARGET_APP_URL': target}):
            failed = await sessions.trial(created['id'], case_id, edited['revision'], 'hypothesis-trial', target)
            self.assertTrue(await Worker(self.store).run_once())
            experiment = await sessions.get(failed['id'])
        self.assertEqual(experiment['data']['trialResult']['status'], 'failed')
        self.assertFalse(experiment['data']['trialResult']['applicationBugConfirmed'])
        self.assertEqual(result['data']['cases'][0]['draft']['expectationSource'], 'observed')
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 0)
        self.assertEqual(server.writes, [])

    async def test_reviewed_edits_publication_and_duplicate_retry_preserve_pinned_history(self):
        from test_agent_drafts import fixture
        from core.agent_drafts import review_case
        sessions, job, row = await self.create()
        graph, case = fixture()
        row['data']['graph'] = graph
        row['data']['cases'] = [{'id': 'case-one', **review_case(case, graph)}]
        row = await sessions.save(job, row['data'], row['revision'])
        with self.assertRaises(JobConflict): await sessions.publish(job['id'], 'case-one', row['revision'], fixtures.TARGET)
        await self.store.finish(job['id'], job['owner_token'], 'completed')
        first = await sessions.publish(job['id'], 'case-one', row['revision'], fixtures.TARGET)
        second = await sessions.publish(job['id'], 'case-one', row['revision'], fixtures.TARGET)
        self.assertEqual(first['testId'], second['testId'])
        self.assertTrue(second['alreadyPublished'])
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 1)
        self.assertEqual((await self.query('SELECT count(*) FROM test_revisions'))[0][0], 1)
        changed = {**case, 'name': 'Revised smoke case'}
        edited = await sessions.edit_case(job['id'], 'case-one', row['revision'], changed)
        self.assertEqual(edited['data']['cases'][0]['draft']['name'], changed['name'])
        with self.assertRaises(JobConflict): await sessions.edit_case(job['id'], 'case-one', row['revision'], case)
        self.assertEqual((await self.query('SELECT name FROM tests'))[0][0], case['name'])
        self.assertNotIn('critic', edited['data']['cases'][0])
        await self.query('DELETE FROM tests')
        restored = await sessions.edit_case(job['id'], 'case-one', edited['revision'], case)
        with self.assertRaises(JobConflict):
            await sessions.publish(job['id'], 'case-one', restored['revision'], fixtures.TARGET)
