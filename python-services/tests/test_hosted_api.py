import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
from api.main import app
from core.hosted_identity import IdentityError


class HostedApiTests(unittest.TestCase):
    def test_all_routes_are_guarded_even_without_operator_feature_flags_and_binding_fails_closed(self):
        verify = AsyncMock(return_value={'team': 'one', 'role': 'viewer', 'subjectHash': 'digest'})
        binding = AsyncMock()
        with patch('api.main.get_pool', new_callable=AsyncMock), patch('api.main.close_pool', new_callable=AsyncMock), \
             patch.dict(os.environ, {'ENABLE_HOSTED_IDENTITY': 'true'}), \
             patch('core.hosted_identity.verifier', return_value=SimpleNamespace(verify=verify)), \
             patch('core.hosted_identity.require_database_binding', binding), TestClient(app) as client:
            self.assertEqual(client.get('/health').status_code, 200)
            self.assertEqual(client.get('/identity').status_code, 401)
            headers = {'Authorization': 'Bearer signed-test-token'}
            self.assertEqual(client.get('/identity', headers=headers).json()['role'], 'viewer')
            self.assertEqual(client.post('/jobs', headers=headers, json={}).status_code, 403)
            self.assertEqual(client.get('/artifacts/00000000-0000-4000-8000-000000000001/trace', headers=headers).status_code, 403)
            binding.side_effect = IdentityError(503)
            self.assertEqual(client.get('/identity', headers=headers).status_code, 503)

    def test_hosted_configuration_cannot_fall_back_to_local_operator_token(self):
        with patch('api.main.get_pool', new_callable=AsyncMock), patch('api.main.close_pool', new_callable=AsyncMock), \
             patch.dict(os.environ, {'ENABLE_HOSTED_IDENTITY': 'true', 'SESSION_ADMIN_TOKEN': 'local-' + 'x' * 32}, clear=True), TestClient(app) as client:
            response = client.get('/identity', headers={'Authorization': 'Bearer local-' + 'x' * 32})
            self.assertEqual(response.status_code, 503)
