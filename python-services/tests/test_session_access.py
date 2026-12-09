import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, patch

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from api.main import app


class SessionAccessTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("api.main.get_pool", new_callable=AsyncMock))
        stack.enter_context(patch("api.main.close_pool", new_callable=AsyncMock))
        self.token = "operator-test-token-" + "a" * 32
        stack.enter_context(patch.dict(os.environ, {"ENABLE_TARGET_SESSIONS": "true",
            "SESSION_ADMIN_TOKEN": self.token, "SESSION_ENCRYPTION_KEYS": Fernet.generate_key().decode(),
            "SESSION_ALLOWED_ORIGINS": "https://staging.example", "TARGET_APP_URL": "https://staging.example/projects"}))
        self.status = stack.enter_context(patch("stores.session_store.SessionStore.status", new_callable=AsyncMock,
            return_value={"available": False, "authenticationVerified": False, "session": None}))
        self.client = stack.enter_context(TestClient(app))

    def test_session_enablement_gates_every_non_health_api_not_just_session_routes(self):
        for path in ["/sessions/status", "/compat/tests", "/instructions/run", "/openapi.json"]:
            self.assertEqual(self.client.get(path).status_code, 401)
        self.status.assert_not_awaited()
        self.assertEqual(self.client.get("/health").status_code, 200)

    def test_valid_bearer_returns_metadata_only_and_ignores_client_target_overrides(self):
        response = self.client.get("/sessions/status?target=https://evil.example", headers={"Authorization": "Bearer " + self.token})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["available"])
        self.status.assert_awaited_once_with("https://staging.example/projects")
        self.assertNotIn("ciphertext", response.text)

    def test_missing_admin_token_fails_closed_and_disabled_feature_stays_closed(self):
        with patch.dict(os.environ, {"SESSION_ADMIN_TOKEN": ""}):
            self.assertEqual(self.client.get("/compat/tests").status_code, 503)
        with patch.dict(os.environ, {"ENABLE_TARGET_SESSIONS": "false"}):
            self.assertEqual(self.client.get("/sessions/status").status_code, 403)
