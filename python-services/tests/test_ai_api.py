import os
from contextlib import ExitStack
from unittest import TestCase
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from api.main import app
from core.ai_service import AiService, AiSettings, AiError
from tests.ai_fixtures import MemoryAiStore, completion


class AiApiTests(TestCase):
    def setUp(self):
        try:
            from api.routers import ai
        except ImportError:
            self.fail("AI diagnostics routes are not implemented")
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(os.environ, {"ENABLE_AI_DIAGNOSTICS": "true", "GROQ_API_KEY": "private-test-key"}))
        stack.enter_context(patch("api.main.get_pool", new_callable=AsyncMock))
        stack.enter_context(patch("api.main.close_pool", new_callable=AsyncMock))
        self.calls = []
        def transport(request):
            self.calls.append(request)
            return completion({"ok": True})
        self.service = AiService(AiSettings.from_env(), MemoryAiStore(), transport=httpx.MockTransport(transport))
        stack.enter_context(patch.object(ai, "get_ai_service", return_value=self.service))
        self.client = stack.enter_context(TestClient(app))

    def test_status_does_not_contact_provider_or_return_secrets(self):
        response = self.client.get("/ai/status")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["budgetSource"], "application")
        self.assertEqual(response.json()["providerQuota"], "managed_by_provider")
        self.assertNotIn("private-test-key", response.text)
        self.assertEqual(self.calls, [])

    def test_connection_check_requires_consent_and_never_reuses_cache(self):
        for body in [{}, {"allowAI": False}, {"allowAI": True, "api_key": "private-sent-key"}]:
            response = self.client.post("/ai/check", json=body)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("private-sent-key", response.text)
        self.assertEqual(self.calls, [])
        for _ in range(2):
            response = self.client.post("/ai/check", json={"allowAI": True})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json()["value"]["ok"])
        self.assertEqual(len(self.calls), 2)

    def test_diagnostics_are_disabled_by_default(self):
        with patch.dict(os.environ, {"ENABLE_AI_DIAGNOSTICS": "false"}):
            self.assertEqual(self.client.get("/ai/status").status_code, 403)
            self.assertEqual(self.client.post("/ai/check", json={"allowAI": True}).status_code, 403)
        self.assertEqual(self.calls, [])

    def test_provider_errors_keep_safe_code_status_and_retry_after(self):
        error = AiError("Wait for the provider rate limit.", code="ai_rate_limit", status_code=429, retry_after_seconds=12)
        with patch.object(self.service, "generate", new_callable=AsyncMock, side_effect=error):
            response = self.client.post("/ai/check", json={"allowAI": True})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["retry-after"], "12")
        self.assertEqual(response.json()["ai"]["code"], "ai_rate_limit")
