import copy
import os
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core.agent_contracts import AgentOptions
from core.agent_orchestrator import Orchestrator
from core.agent_sessions import CreateSession, initial_session
from core.ai_service import AiError, AiResponseError, AiResult
from core.jobs import JobSettings


TARGET = 'https://staging.example/'


def snapshot(index):
    controls = [{'id': str(index) * 24, 'name': 'Catalog', 'rawName': 'Catalog', 'role': 'heading', 'type': '', 'tag': 'h1'}]
    if index == 1:
        controls.append({'id': '3' * 24, 'name': 'Search', 'rawName': 'Search', 'role': 'link', 'tag': 'a',
            'href': TARGET + 'search', 'type': '', 'disabled': False, 'inForm': False, 'navigation': True})
    return {'id': str(index) * 24, 'structuralKey': str(index) * 24, 'url': TARGET,
            'navigationUrl': TARGET, 'controls': controls, 'title': 'Catalog'}


class MemoryStore:
    settings = JobSettings('service')
    def __init__(self, body):
        self.row = {'id': uuid.uuid4(), 'data': initial_session(body, TARGET), 'revision': 1,
                    'budget_tokens': 0, 'explorer_tokens': 0, 'job_status': 'running',
                    'expires_at': datetime.now(timezone.utc) + timedelta(seconds=300)}
        self.history = []
    async def get(self, identity): return copy.deepcopy(self.row)
    async def save(self, job, data, revision):
        if revision != self.row['revision']: return None
        persisted = {s['id'] for s in self.row['data']['graph']['states']}
        for edge in data['graph']['edges']:
            if edge['from'] not in persisted or edge['to'] not in persisted:
                raise AssertionError('Edge preceded destination checkpoint')
        self.row['data'] = copy.deepcopy(data)
        self.row['revision'] += 1
        self.history.append(copy.deepcopy(data))
        return copy.deepcopy(self.row)


class Browser:
    opens = 0
    dispatched = 0
    uncertain = False
    def __init__(self, target, *, options, before_dispatch):
        self.hook = before_dispatch
        self.index = 1
    async def __aenter__(self):
        Browser.opens += 1
        await self.hook()
        return self
    async def __aexit__(self, *args): pass
    async def observe(self): return snapshot(self.index)
    async def visit(self, target):
        await self.hook()
        self.index = 1
    async def act(self, step, control, *, inspection_intent):
        await self.hook()
        Browser.dispatched += 1
        if self.uncertain: raise TimeoutError('Do not persist raw browser diagnostics')
        self.index = 2


class OrchestrationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        Browser.opens = Browser.dispatched = 0
        Browser.uncertain = False
        self.environment = patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'true', 'AGENT_ALLOWED_ORIGINS': TARGET})
        self.environment.start(); self.addCleanup(self.environment.stop)

    async def run_session(self, body, *, service=None):
        store = MemoryStore(body)
        job = {'id': store.row['id'], 'owner_token': uuid.uuid4(), 'payload': {'target': TARGET}}
        await Orchestrator(store, job, browser_factory=Browser, service=service).run()
        return store, job

    async def test_legacy_is_zero_model_and_checkpoints_destination_before_edges(self):
        service = SimpleNamespace(generate=AsyncMock())
        store, job = await self.run_session(CreateSession(goal='Test Search', confirmPageRead=True), service=service)
        self.assertEqual(store.row['data']['status'], 'completed')
        self.assertEqual(store.row['data']['actionCount'], 2)
        self.assertEqual(len(store.row['data']['graph']['edges']), 1)
        self.assertTrue(store.row['data']['cases'])
        self.assertTrue(all(not case['executed'] for case in store.row['data']['cases']))
        service.generate.assert_not_awaited()

    async def test_initial_navigation_and_failed_dispatch_consume_allowance(self):
        store, _ = await self.run_session(CreateSession(goal='Test Search', confirmPageRead=True, options=AgentOptions(maxActions=1)))
        self.assertEqual(store.row['data']['reason'], 'action_limit')
        self.assertEqual(Browser.dispatched, 0)
        Browser.uncertain = True
        store, job = await self.run_session(CreateSession(goal='Test Search', confirmPageRead=True))
        self.assertEqual(store.row['data']['actionCount'], 2)
        self.assertEqual(store.row['data']['journal']['status'], 'dispatched')
        opened = Browser.opens
        await Orchestrator(store, job, browser_factory=Browser).run()
        self.assertEqual(Browser.opens, opened)
        self.assertEqual(store.row['data']['reason'], 'uncertain_action_acknowledgment_required')

    async def test_provider_pause_resumes_only_planner_without_reopening_browser(self):
        service = SimpleNamespace(generate=AsyncMock(side_effect=[
            AiResult({'action': 'finish', 'stateId': '', 'controlRef': '', 'value': '', 'question': '',
                      'reason': '', 'intent': 'unknown', 'inputKind': 'clarification', 'interaction': 'click'}, {}),
            AiError(code='ai_rate_limit', retry_after_seconds=47),
            AiResult({'cases': [], 'questions': [], 'coverageComplete': False, 'remainingObjectives': [], 'inputKind': 'clarification'}, {})]))
        store, job = await self.run_session(CreateSession(goal='Test Search', mode='llm', allowAI=True,
            confirmPageRead=True, options=AgentOptions(profile='planner_only')), service=service)
        self.assertEqual(store.row['data']['stage'], 'plan')
        opened = Browser.opens
        await Orchestrator(store, job, browser_factory=Browser, service=service).run()
        self.assertEqual(Browser.opens, opened)
        self.assertEqual(store.row['data']['stage'], 'done')

    async def test_malformed_correction_checkpoint_survives_provider_pause(self):
        service = SimpleNamespace(generate=AsyncMock(side_effect=[AiResponseError(), AiError(code='ai_rate_limit')]))
        store, job = await self.run_session(CreateSession(goal='Test Search', mode='llm', allowAI=True,
            confirmPageRead=True, options=AgentOptions(exploration='model')), service=service)
        self.assertEqual(store.row['data']['corrections'], 1)
        self.assertTrue(store.row['data']['correctionPending'])
        self.assertIsNotNone(store.row['data']['explorerPayload'])
        self.assertTrue(any(event['code'] == 'malformed_decision_checkpointed' for event in store.row['data']['events']))
        self.assertTrue(store.row['data']['evidenceDiagnostics'])
        self.assertNotIn('selector', str(store.row['data']['evidenceDiagnostics']))
        service.generate = AsyncMock(side_effect=AiResponseError())
        await Orchestrator(store, job, browser_factory=Browser, service=service).run()
        self.assertEqual(store.row['data']['reason'], 'malformed_decision_limit')
        self.assertEqual(store.row['data']['corrections'], 1)

    async def test_branch_leaf_does_not_stop_other_branch_and_restoration_is_counted(self):
        class BranchBrowser(Browser):
            async def observe(self):
                result = snapshot(self.index)
                if self.index == 1:
                    other = copy.deepcopy(result['controls'][1])
                    other.update(id='4' * 24, href=TARGET + 'second')
                    result['controls'].append(other)
                return result
            async def act(self, step, control, *, inspection_intent):
                await self.hook()
                self.index = 2 if control['id'] == '3' * 24 else 5
        store = MemoryStore(CreateSession(goal='Test Search', confirmPageRead=True,
                                         options=AgentOptions(maxDepth=1, maxActions=4)))
        job = {'id': store.row['id'], 'owner_token': uuid.uuid4(), 'payload': {'target': TARGET}}
        await Orchestrator(store, job, browser_factory=BranchBrowser).run()
        self.assertEqual(store.row['data']['actionCount'], 4)
        self.assertEqual({edge['to'] for edge in store.row['data']['graph']['edges']}, {'2' * 24, '5' * 24})
        self.assertEqual(store.row['data']['status'], 'completed')

    async def test_deadline_and_state_limit_leave_saved_partial_evidence(self):
        store = MemoryStore(CreateSession(goal='Test Search', confirmPageRead=True))
        job = {'id': store.row['id'], 'owner_token': uuid.uuid4(), 'payload': {'target': TARGET}}
        store.row['expires_at'] = datetime.now(timezone.utc) - timedelta(seconds=1)
        await Orchestrator(store, job, browser_factory=Browser).run()
        self.assertEqual(store.row['data']['reason'], 'time_limit')
        self.assertEqual(store.row['data']['actionCount'], 0)
        store, _ = await self.run_session(CreateSession(goal='Test Search', confirmPageRead=True,
            options=AgentOptions(maxStates=1)))
        self.assertEqual(store.row['data']['reason'], 'state_limit')
        self.assertEqual(len(store.row['data']['graph']['states']), 2)
