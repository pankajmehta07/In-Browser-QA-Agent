import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from api.main import app


class ImportApiTests(unittest.TestCase):
    def test_preview_does_not_apply_and_apply_requires_digest_and_confirmation(self):
        token = 'import-operator-' + 'x' * 32
        identity = '00000000-0000-4000-8000-000000000001'
        repository = SimpleNamespace(stage=AsyncMock(return_value={'id': identity, 'expires_at': datetime.now(timezone.utc)}), apply=AsyncMock(return_value=[]))
        report = {'digest': 'a' * 64, 'candidates': [], 'counts': {}}
        with patch('api.main.get_pool', new_callable=AsyncMock), patch('api.main.close_pool', new_callable=AsyncMock), \
             patch.dict(os.environ, {'ENABLE_REVIEWED_IMPORTS': 'true', 'ENABLE_BACKGROUND_JOBS': 'true', 'SESSION_ADMIN_TOKEN': token}), \
             patch('api.routers.imports.ReviewedImportStore', return_value=repository), patch('api.routers.imports.decode_preview', return_value=report), TestClient(app) as client:
            headers = {'Authorization': 'Bearer ' + token}
            self.assertEqual(client.post('/imports/preview', json={'format': 'legacy', 'source': 'e30='}).status_code, 401)
            self.assertEqual(client.post('/imports/preview', json={'format': 'legacy', 'source': 'e30='}, headers=headers).status_code, 200)
            repository.apply.assert_not_awaited()
            body = {'confirm': True, 'digest': report['digest'], 'selected': [0]}
            self.assertEqual(client.post(f'/imports/{identity}/apply', json={**body, 'confirm': False}, headers=headers).status_code, 422)
            self.assertEqual(client.post(f'/imports/{identity}/apply', json=body, headers=headers).status_code, 200)
            repository.apply.assert_awaited_once()
