import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from core.agent_browser import BrowserObserver
from core.agent_contracts import Draft, digest
from core.agent_sessions import CreateSession, initial_session
from core.job_worker import Worker
from stores.agent_store import AgentStore
import test_job_store_postgres as fixtures


@unittest.skipUnless(os.getenv('MIGRATION_TEST_ADMIN_DSN') and os.getenv('RUN_PLAN_BROWSER_TESTS') == '1', 'Owned browser and isolated PostgreSQL')
class AdaptivePostgresTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    drop = fixtures.JobStorePostgresTests.drop
    query = fixtures.JobStorePostgresTests.query

    async def test_fresh_bound_creation_and_exact_future_outcome_keep_intent_and_budget(self):
        from test_adaptive_browser import Handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        server.reads, server.writes = [], []
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(thread.join); self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        target = f'http://127.0.0.1:{server.server_port}/'
        with patch.dict(os.environ, {'ENABLE_ADAPTIVE_AGENT': 'true', 'ENABLE_PAGE_AGENT': 'true',
                'AGENT_ALLOWED_ORIGINS': target, 'AGENT_ALLOW_LOOPBACK': 'true', 'TARGET_APP_URL': target}):
            async with BrowserObserver(target) as browser: state = await browser.observe()
            state['path'] = []
            def step(name, role, action, value=''):
                control = next(c for c in state['controls'] if c['name'] == name and c['role'] == role)
                return {'stateId': state['id'], 'controlRef': control['id'], 'action': action, 'value': value}
            outcome = step('Records', 'list', 'check_visible')
            outcome['recordOutcomeBinding'] = 'record_name'
            case = Draft.model_validate({'name': 'Create a disposable record', 'category': 'creation',
                'expected': 'The exact new record is listed.', 'expectationSource': 'hypothesis', 'requirementId': '',
                'evidence': [state['id']], 'prerequisites': [], 'testData': [{'name': 'record_name', 'value': 'Owned result'}],
                'setupSteps': [], 'steps': [step('Name', 'textbox', 'type', 'Owned'), step('Create', 'button', 'click')],
                'assertions': [outcome], 'cleanupSteps': []}).model_dump()
            data = initial_session(CreateSession(goal='Test creation', confirmPageRead=True), target)
            data['graph']['states'] = [state]
            data['cases'] = [{'id': 'create-case', 'draft': case, 'errors': [], 'advisories': [], 'status': 'ready', 'executed': False}]
            data.update(status='completed', stage='done')
            sessions = AgentStore(self.store.settings)
            source = await sessions.create('source', data, target)
            job = await self.store.claim()
            await self.store.finish(job['id'], job['owner_token'], 'completed')
            scope = {'profile': 'workflow', 'navigationOrigins': [target],
                     'writes': [{'endpoint': target + 'api/items', 'payload': {'name': 'Owned'}, 'purpose': 'create'}]}
            trial = await sessions.adaptive(source['id'], 'create-case', 1, 'adaptive', target, scope)
            pinned = trial['data']['intentDigest']
            self.assertEqual((await sessions.adaptive(source['id'], 'create-case', 1, 'adaptive', target, scope))['id'], trial['id'])
            self.assertTrue(await Worker(self.store).run_once())
            result = await sessions.get(trial['id'])
        self.assertEqual(result['data']['trialResult']['status'], 'passed', result['data']['reason'])
        self.assertEqual(result['data']['intentDigest'], pinned)
        self.assertEqual(digest(result['data']['testIntent']), pinned)
        self.assertEqual(result['data']['actionCount'], 4)
        self.assertEqual(result['budget_tokens'], 0)
        self.assertEqual(len(server.writes), 1)
        self.assertEqual((await self.query('SELECT count(*) FROM tests'))[0][0], 0)
        self.assertFalse(result['data']['trialResult']['network'][0]['ownershipEstablished'])
