import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from api.main import app
from core.ai_service import AiError


IDENTITY = "00000000-0000-0000-0000-000000000001"


class ReviewAccessTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("api.main.get_pool", new_callable=AsyncMock))
        stack.enter_context(patch("api.main.close_pool", new_callable=AsyncMock))
        stack.enter_context(patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "ENABLE_BACKGROUND_JOBS": "true",
            "ENABLE_SCAN_REVIEW": "true", "SCAN_ALLOWED_ORIGINS": "https://staging.example",
            "TARGET_APP_URL": "https://staging.example/", "SESSION_ADMIN_TOKEN": "s" * 40}))
        self.headers = {"Authorization": "Bearer " + "s" * 40}
        self.row = {"revision": 2, "report": {"version": 1, "status": "partial", "pages": [], "findings": []}}
        self.store = MagicMock(get=AsyncMock(return_value=self.row), save_review=AsyncMock(return_value={"revision": 2}))
        stack.enter_context(patch("api.routers.site_analysis.ScanStore", return_value=self.store))
        stack.enter_context(patch("api.routers.site_analysis.get_ai_service", return_value=object()))
        self.review = stack.enter_context(patch("api.routers.site_analysis.review_scan", new_callable=AsyncMock,
            return_value={"classification": "advisory", "review": {"summary": "Partial evidence", "priorities": []}, "metadata": {}}))
        self.client = stack.enter_context(TestClient(app))

    def test_review_requires_explicit_consent_matching_revision_and_enabled_feature(self):
        endpoint = f"/site-analysis/{IDENTITY}/review"
        self.assertEqual(self.client.post(endpoint, headers=self.headers, json={"allowAI": False, "expectedRevision": 2}).status_code, 422)
        self.assertEqual(self.client.post(endpoint, headers=self.headers, json={"allowAI": True, "expectedRevision": 1}).status_code, 409)
        with patch.dict(os.environ, {"ENABLE_SCAN_REVIEW": "false"}):
            self.assertEqual(self.client.post(endpoint, headers=self.headers, json={"allowAI": True, "expectedRevision": 2}).status_code, 403)
        self.review.assert_not_awaited()

    def test_review_is_saved_only_if_evidence_revision_still_matches(self):
        response = self.client.post(f"/site-analysis/{IDENTITY}/review", headers=self.headers, json={"allowAI": True, "expectedRevision": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["classification"], "advisory")
        self.store.save_review.assert_awaited_once()
        self.store.save_review.return_value = None
        self.assertEqual(self.client.post(f"/site-analysis/{IDENTITY}/review", headers=self.headers,
            json={"allowAI": True, "expectedRevision": 2}).status_code, 409)

    def test_provider_cooldown_is_preserved_and_evidence_is_not_overwritten(self):
        self.review.side_effect = AiError("Provider cooling down", code="provider_rate_limit", status_code=429, retry_after_seconds=15)
        response = self.client.post(f"/site-analysis/{IDENTITY}/review", headers=self.headers, json={"allowAI": True, "expectedRevision": 2})
        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.headers["retry-after"], "15")
        self.store.save_review.assert_not_awaited()

    def test_configuration_and_workbook_are_authenticated_and_download_is_fixed_format(self):
        self.assertEqual(self.client.get("/site-analysis/configuration").status_code, 401)
        response = self.client.get("/site-analysis/configuration", headers=self.headers)
        self.assertTrue(response.json()["ready"])
        workbook = self.client.get(f"/site-analysis/{IDENTITY}/workbook", headers=self.headers)
        self.assertEqual(workbook.status_code, 200)
        self.assertTrue(workbook.content.startswith(b"PK"))
        self.assertIn("attachment", workbook.headers["content-disposition"])
