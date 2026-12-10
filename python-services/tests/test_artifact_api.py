import io
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, patch
from PIL import Image
from fastapi.testclient import TestClient
from api.main import app
from api.dashboard_dto import _result
from core.run_artifacts import publish


class ArtifactApiTests(unittest.TestCase):
    def test_only_authenticated_run_linked_content_can_be_compared_without_exposing_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory, 'final.png'); Image.new('RGB', (10, 10), 'white').save(path)
            artifact = publish(path, directory, 'final')
            value = {'status': 'passed', 'steps': [], 'test_id': str(uuid.uuid4()), 'test_revision': 1,
                     'target_url': 'https://staging.example/', 'artifacts': {'final': artifact}}
            self.assertNotIn(directory, str(_result(value)))
            token = 'artifact-operator-' + 'x' * 32
            with patch('api.main.get_pool', new_callable=AsyncMock), patch('api.main.close_pool', new_callable=AsyncMock), \
                 patch.dict(os.environ, {'ENABLE_RUN_ARTIFACTS': 'true', 'SESSION_ADMIN_TOKEN': token, 'RUN_ARTIFACT_ROOT': directory}), \
                 patch('api.routers.artifacts.get_run_by_id', new_callable=AsyncMock, return_value={'result_json': value}), TestClient(app) as client:
                first, second = str(uuid.uuid4()), str(uuid.uuid4())
                headers = {'Authorization': 'Bearer ' + token}
                self.assertEqual(client.get(f'/artifacts/{first}/final').status_code, 401)
                image = client.get(f'/artifacts/{first}/final', headers=headers)
                self.assertEqual(image.status_code, 200); self.assertEqual(image.headers['cache-control'], 'no-store')
                body = {'baselineRunId': first, 'currentRunId': second, 'confirm': True}
                response = client.post('/artifacts/compare', json=body, headers=headers)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['changedPixels'], 0)
                self.assertEqual(client.post('/artifacts/compare', json={**body, 'confirm': False}, headers=headers).status_code, 422)
                path.write_bytes(b'changed')
                self.assertEqual(client.get(f'/artifacts/{first}/final', headers=headers).status_code, 404)
