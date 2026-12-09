import os
import unittest
import uuid
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
from fastapi.testclient import TestClient

from api.main import app
from core.agent_sessions import CreateSession, initial_session


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack(); self.addCleanup(stack.close)
        stack.enter_context(patch('api.main.get_pool', new_callable=AsyncMock))
        stack.enter_context(patch('api.main.close_pool', new_callable=AsyncMock))
        self.target = 'https://staging.example/'
        self.token = 'private-operator-' + 'x' * 32
        stack.enter_context(patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'true', 'ENABLE_BACKGROUND_JOBS': 'true',
            'TARGET_APP_URL': self.target, 'AGENT_ALLOWED_ORIGINS': self.target, 'SESSION_ADMIN_TOKEN': self.token}))
        self.row = {'id': uuid.uuid4(), 'revision': 1, 'budget_tokens': 0, 'explorer_tokens': 0, 'job_status': 'queued',
                    'data': initial_session(CreateSession(goal='Test search', confirmPageRead=True), self.target)}
        self.store = SimpleNamespace(create=AsyncMock(return_value=self.row), get=AsyncMock(return_value=self.row),
            list=AsyncMock(return_value=[self.row]), resume=AsyncMock(return_value=self.row), recover=AsyncMock(),
            edit_case=AsyncMock(return_value=self.row), trial=AsyncMock(return_value=self.row),
            trials=AsyncMock(return_value=[]), publish=AsyncMock(return_value={'testId': 'one', 'alreadyPublished': False}))
        stack.enter_context(patch('api.routers.page_agent.AgentStore', return_value=self.store))
        self.client = stack.enter_context(TestClient(app))
        self.headers = {'Authorization': 'Bearer ' + self.token, 'Idempotency-Key': 'one', 'Expected-Target': self.target}

    def test_operator_scope_and_explicit_provider_consent_are_required(self):
        body = {'goal': 'Test search', 'confirmPageRead': True}
        self.assertEqual(self.client.post('/page-agent', json=body).status_code, 401)
        response = self.client.post('/page-agent', json=body, headers=self.headers)
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.headers['location'], '/page-agent/' + str(self.row['id']))
        for extra in ({'mode': 'llm'}, {'selector': '#secret'}, {'storage_state': {}}):
            self.assertEqual(self.client.post('/page-agent', json={**body, **extra}, headers=self.headers).status_code, 422)
        self.store.create.assert_awaited_once()

    def test_changed_target_and_disabled_feature_cannot_enqueue(self):
        body = {'goal': 'Test search', 'confirmPageRead': True}
        self.assertEqual(self.client.post('/page-agent', json=body, headers={**self.headers, 'Expected-Target': 'https://other.example/'}).status_code, 409)
        with patch.dict(os.environ, {'ENABLE_PAGE_AGENT': 'false'}):
            self.assertEqual(self.client.post('/page-agent', json=body, headers=self.headers).status_code, 403)
        self.store.create.assert_not_awaited()

    def test_list_status_and_explicit_resume_never_expose_private_snapshots(self):
        self.row['data']['graph']['states'].append({'id': 'one', 'url': self.target, 'title': 'Catalog',
            'navigationUrl': self.target + '?token=private', 'controls': [{'selector': '#private'}]})
        response = self.client.get('/page-agent/' + str(self.row['id']), headers=self.headers)
        self.assertNotIn('private', response.text)
        self.assertEqual(self.client.get('/page-agent', headers=self.headers).status_code, 200)
        self.assertEqual(self.client.post(f"/page-agent/{self.row['id']}/resume", headers=self.headers,
                                         json={'confirm': True, 'acknowledgeUncertain': True}).status_code, 202)
        self.store.resume.assert_awaited_once_with(self.row['id'], acknowledge=True)

    def test_draft_actions_require_revision_and_separate_confirmation(self):
        from test_agent_drafts import fixture
        _, draft = fixture()
        root = f"/page-agent/{self.row['id']}/cases/case-one"
        for suffix in ('/trial', '/publish'):
            self.assertEqual(self.client.post(root + suffix, headers=self.headers, json={'confirm': True}).status_code, 422)
            self.assertEqual(self.client.post(root + suffix, headers=self.headers, json={'confirm': False, 'expectedRevision': 1}).status_code, 422)
        body = {'confirm': True, 'expectedRevision': 1}
        self.assertEqual(self.client.put(root, headers=self.headers, json={**body, 'draft': draft}).status_code, 200)
        self.store.edit_case.assert_awaited_once_with(self.row['id'], 'case-one', 1, draft)
        self.assertEqual(self.client.post(root + '/trial', headers=self.headers, json=body).status_code, 202)
        self.store.trial.assert_awaited_once_with(self.row['id'], 'case-one', 1, 'one', self.target)
        self.assertEqual(self.client.post(root + '/publish', headers=self.headers, json=body).status_code, 200)
        self.store.publish.assert_awaited_once_with(self.row['id'], 'case-one', 1, self.target)

    def test_adaptive_scope_is_opt_in_and_operator_bounded(self):
        self.store.adaptive = AsyncMock(return_value=self.row)
        root = f"/page-agent/{self.row['id']}/cases/case-one/adaptive"
        body = {'confirm': True, 'expectedRevision': 1, 'authorization': {'navigationOrigins': [self.target]}}
        with patch.dict(os.environ, {'ENABLE_ADAPTIVE_AGENT': 'false'}):
            self.assertEqual(self.client.post(root, headers=self.headers, json=body).status_code, 409)
        self.store.adaptive.assert_not_awaited()
        with patch.dict(os.environ, {'ENABLE_ADAPTIVE_AGENT': 'true'}):
            invalid = {**body, 'authorization': {'navigationOrigins': [self.target], 'apiOrigins': ['https://outside.example']}}
            self.assertEqual(self.client.post(root, headers=self.headers, json=invalid).status_code, 409)
            self.assertEqual(self.client.post(root, headers=self.headers, json=body).status_code, 202)
        self.store.adaptive.assert_awaited_once()

    def test_feedback_requires_consent_and_never_executes_browser_steps(self):
        self.store.refine = AsyncMock(return_value=self.row)
        self.store.messages = AsyncMock(return_value=[])
        root = f"/page-agent/{self.row['id']}/cases/case-one/refine"
        body = {'confirm': True, 'expectedRevision': 1, 'message': 'Use stronger assertions.'}
        self.assertEqual(self.client.post(root, headers=self.headers, json=body).status_code, 422)
        self.store.refine.assert_not_awaited()
        self.assertEqual(self.client.post(root, headers=self.headers, json={**body, 'allowAI': True}).status_code, 202)
        self.store.refine.assert_awaited_once()
        self.assertEqual(self.client.get(f"/page-agent/{self.row['id']}/messages", headers=self.headers).json(), [])
