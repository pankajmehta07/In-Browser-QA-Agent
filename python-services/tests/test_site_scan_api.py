import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from api.main import app


IDENTITY = "00000000-0000-0000-0000-000000000001"


class ScanAccessTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("api.main.get_pool", new_callable=AsyncMock))
        stack.enter_context(patch("api.main.close_pool", new_callable=AsyncMock))
        stack.enter_context(patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "ENABLE_BACKGROUND_JOBS": "true",
            "ENABLE_TARGET_SESSIONS": "false", "SESSION_ADMIN_TOKEN": "s" * 40}))
        self.headers = {"Authorization": "Bearer " + "s" * 40}
        self.store = MagicMock(get=AsyncMock(return_value=None), list=AsyncMock(return_value=[]))
        stack.enter_context(patch("api.routers.site_analysis.ScanStore", return_value=self.store))
        self.client = stack.enter_context(TestClient(app))

    def test_scan_enablement_gates_non_health_routes_and_missing_token_fails_closed(self):
        with patch.dict(os.environ, {"ENABLE_BACKGROUND_JOBS": "false"}):
            self.assertEqual(self.client.get("/site-analysis").status_code, 401)
            self.assertEqual(self.client.get("/compat/tests").status_code, 401)
            self.assertEqual(self.client.get("/health").status_code, 200)
            with patch.dict(os.environ, {"SESSION_ADMIN_TOKEN": ""}):
                self.assertEqual(self.client.get("/site-analysis").status_code, 503)
        self.store.list.assert_not_awaited()

    def test_readback_and_missing_evidence_do_not_start_a_scan(self):
        self.assertEqual(self.client.get("/site-analysis", headers=self.headers).json(), [])
        self.assertEqual(self.client.get("/site-analysis/" + IDENTITY, headers=self.headers).status_code, 404)
        self.assertEqual(self.client.get("/site-analysis?limit=101", headers=self.headers).status_code, 422)
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "false"}):
            self.assertEqual(self.client.get("/site-analysis", headers=self.headers).status_code, 403)
