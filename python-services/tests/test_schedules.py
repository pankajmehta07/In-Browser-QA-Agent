import os
import unittest
from unittest.mock import patch
from unittest.mock import AsyncMock
from types import SimpleNamespace
from pydantic import ValidationError


class ScheduleContracts(unittest.TestCase):
    def test_schedule_requires_bounded_explicit_repeated_execution_consent(self):
        from core.schedules import ScheduleRequest
        base = {'tests': [{'test_id': '00000000-0000-4000-8000-000000000001', 'revision': 1}],
                'confirmRepeatedExecution': True}
        request = ScheduleRequest.model_validate(base)
        self.assertEqual(request.intervalMinutes, 60)
        for extra in ({'confirmRepeatedExecution': False}, {'intervalMinutes': 1}, {'lifetimeHours': 169},
                      {'maxRuns': 25}, {'startsAfterMinutes': 0}, {'target': 'https://outside.example'}):
            with self.assertRaises(ValidationError): ScheduleRequest.model_validate({**base, **extra})

    def test_enabled_schedules_also_require_existing_execution_and_queue_flags(self):
        from core.schedules import enabled
        with patch.dict(os.environ, {}, clear=True): self.assertFalse(enabled())
        with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true'}, clear=True): self.assertFalse(enabled())
        with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'ENABLE_SAVED_PLAN_RUNS': 'true'}, clear=True): self.assertTrue(enabled())

    def test_schedule_api_requires_operator_target_revision_and_repeated_consent(self):
        from api.main import app
        from fastapi.testclient import TestClient
        token = 'schedule-operator-' + 'x' * 32
        target = 'https://staging.example/'
        row = {'id': '00000000-0000-4000-8000-000000000001', 'last_job_id': None, 'enabled': True,
               'reason': 'authorized', 'target': target, 'interval_minutes': 60, 'run_count': 0, 'max_runs': 3,
               'next_at': 'next', 'expires_at': 'expiry', 'created_at': 'created'}
        store = SimpleNamespace(create=AsyncMock(return_value=row), list=AsyncMock(return_value=[row]), cancel=AsyncMock(return_value=row))
        with patch('api.main.get_pool', new_callable=AsyncMock), patch('api.main.close_pool', new_callable=AsyncMock), \
             patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'ENABLE_SAVED_PLAN_RUNS': 'true', 'SESSION_ADMIN_TOKEN': token, 'TARGET_APP_URL': target}), \
             patch('api.routers.schedules.ScheduleStore', return_value=store), TestClient(app) as client:
            headers = {'Authorization': 'Bearer ' + token, 'Idempotency-Key': 'schedule-one', 'Expected-Target': target}
            body = {'tests': [{'test_id': row['id'], 'revision': 1}], 'confirmRepeatedExecution': True}
            self.assertEqual(client.post('/schedules', json=body).status_code, 401)
            self.assertEqual(client.post('/schedules', json={**body, 'confirmRepeatedExecution': False}, headers=headers).status_code, 422)
            self.assertEqual(client.post('/schedules', json=body, headers={**headers, 'Expected-Target': 'https://other.example/'}).status_code, 409)
            store.create.assert_not_awaited()
            self.assertEqual(client.post('/schedules', json=body, headers=headers).status_code, 201)
            store.create.assert_awaited_once()
            with patch.dict(os.environ, {'ENABLE_SCHEDULED_SUITES': 'false'}):
                self.assertEqual(client.post('/schedules', json=body, headers=headers).status_code, 403)
                self.assertEqual(client.post(f"/schedules/{row['id']}/cancel", json={'confirm': True}, headers=headers).status_code, 200)
