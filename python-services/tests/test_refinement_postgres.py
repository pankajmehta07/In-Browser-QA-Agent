import os
import unittest
import uuid
from unittest.mock import patch
from types import SimpleNamespace
from core.agent_orchestrator import Orchestrator
from core.ai_service import AiResult
from core.agent_sessions import CreateSession, initial_session
from core.agent_refinement import RefinementRequest
from core.agent_drafts import review_case
from core.jobs import JobConflict, JobSettings
from stores.agent_store import AgentStore
from test_agent_drafts import fixture
import test_job_store_postgres as fixtures


@unittest.skipUnless(os.getenv('MIGRATION_TEST_ADMIN_DSN'), 'Isolated PostgreSQL')
class RefinementPostgresTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    drop = fixtures.JobStorePostgresTests.drop
    query = fixtures.JobStorePostgresTests.query

    async def prepare(self):
        graph, case = fixture()
        data = initial_session(CreateSession(goal='Test catalog', confirmPageRead=True), fixtures.TARGET)
        data.update(graph=graph, cases=[{'id': 'case', **review_case(case, graph)}], status='completed', stage='done')
        sessions = AgentStore(self.store.settings)
        source = await sessions.create('source', data, fixtures.TARGET)
        job = await self.store.claim(); await self.store.finish(job['id'], job['owner_token'], 'completed')
        body = RefinementRequest(confirm=True, expectedRevision=1, allowAI=True, message='Focus this draft on rendering.')
        return sessions, source, body, case

    async def test_apply_is_atomic_scoped_idempotent_and_does_not_change_published_test(self):
        sessions, source, body, case = await self.prepare()
        published = await sessions.publish(source['id'], 'case', 1, fixtures.TARGET)
        child = await sessions.refine(source['id'], 'case', body, 'refine-one', fixtures.TARGET)
        job = await self.store.claim()
        proposal = {'draft': {**case, 'name': 'Focused rendering'}, 'summary': 'Focused the selected draft.'}
        self.assertIsNone(await sessions.apply_refinement({**job, 'owner_token': uuid.uuid4()}, 1, proposal))
        result = await sessions.apply_refinement(job, 1, proposal)
        self.assertEqual(result['data']['stage'], 'applied')
        self.assertEqual((await sessions.get(source['id']))['data']['cases'][0]['draft']['name'], 'Focused rendering')
        self.assertEqual((await sessions.refine(source['id'], 'case', body, 'refine-one', fixtures.TARGET))['id'], child['id'])
        self.assertIsNone(await sessions.apply_refinement(job, 1, proposal))
        self.assertEqual((await self.query('SELECT name FROM tests'))[0][0], case['name'])
        self.assertEqual((await self.query('SELECT count(*) FROM test_revisions'))[0][0], 1)
        self.assertEqual([row['role'] for row in await sessions.messages(source['id'])], ['user', 'assistant'])
        self.assertIsNone(await AgentStore(JobSettings('other')).get(child['id']))
        self.assertEqual(await AgentStore(JobSettings('other')).messages(source['id']), [])
        self.assertEqual((await self.query('SELECT count(*) FROM background_jobs'))[0][0], 2)

    async def test_stale_feedback_never_overwrites_a_manual_edit(self):
        sessions, source, body, case = await self.prepare()
        child = await sessions.refine(source['id'], 'case', body, 'feedback', fixtures.TARGET)
        job = await self.store.claim()
        await sessions.edit_case(source['id'], 'case', 1, {**case, 'name': 'Manual correction'})
        self.assertIsNone(await sessions.apply_refinement(job, 1,
            {'draft': {**case, 'name': 'Old model proposal'}, 'summary': 'Changed'}))
        self.assertEqual((await sessions.get(source['id']))['data']['cases'][0]['draft']['name'], 'Manual correction')
        self.assertEqual(len(await sessions.messages(source['id'])), 1)
        with self.assertRaises(JobConflict): await sessions.refine(source['id'], 'case', body, 'new-key', fixtures.TARGET)

    async def test_goal_handoff_requires_confirmation_and_never_expands_scope(self):
        sessions, source, body, case = await self.prepare()
        body = RefinementRequest(confirm=True, expectedRevision=1, allowAI=True, message='Focus on catalog headings',
            goal='Test catalog headings', confirmGoalChange=True)
        child = await sessions.refine(source['id'], 'case', body, 'handoff', fixtures.TARGET)
        job = await self.store.claim()
        await sessions.apply_refinement(job, 1, {'draft': case, 'summary': 'Changed the explicitly requested goal.'})
        current = await sessions.get(source['id'])
        self.assertEqual(current['data']['goal'], body.goal)
        self.assertEqual(current['data']['target'], source['data']['target'])
        self.assertIsNone(current['data'].get('authorization'))

    async def test_real_orchestration_refines_without_opening_a_browser(self):
        sessions, source, body, case = await self.prepare()
        child = await sessions.refine(source['id'], 'case', body, 'one-model-stage', fixtures.TARGET)
        job = await self.store.claim()
        calls = []
        async def generate(task, payload, output_type, **options):
            calls.append(task)
            value = output_type.model_validate({'draft': {**case, 'name': 'Conversation-local revision'}, 'summary': 'Focused draft.'}).model_dump()
            options['validate'](value)
            return AiResult(value, {'budgetTokens': 0, 'cacheHit': True})
        def forbidden_browser(*args, **kwargs): raise AssertionError('Refinement must not open a browser')
        with patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': fixtures.TARGET}):
            result = await Orchestrator(sessions, job, browser_factory=forbidden_browser,
                                        service=SimpleNamespace(generate=generate)).run()
        self.assertEqual(result['status'], 'applied')
        self.assertEqual(calls, ['workflow'])
        self.assertEqual((await sessions.get(source['id']))['data']['cases'][0]['draft']['name'], 'Conversation-local revision')
        self.assertEqual((await sessions.get(child['id']))['data']['actionCount'], 0)
