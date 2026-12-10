import os
import unittest
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from api.main import app
from core.jobs import JobRequest, request_hash


IDENTITY = "00000000-0000-0000-0000-000000000001"
TARGET = "https://staging.example/"


class JobApiTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch("api.main.get_pool", new_callable=AsyncMock))
        stack.enter_context(patch("api.main.close_pool", new_callable=AsyncMock))
        self.token = "private-operator-" + "x" * 32
        stack.enter_context(patch.dict(os.environ, {"ENABLE_BACKGROUND_JOBS": "true", "ENABLE_TARGET_SESSIONS": "false",
            "SESSION_ADMIN_TOKEN": self.token, "TARGET_APP_URL": TARGET}))
        self.body = {"kind": "workflow_preview", "instruction": "Test login", "confirm_page_read": True, "allow_ai": True}
        self.row = {"id": IDENTITY, "kind": "workflow_preview", "status": "queued", "checkpoint": {},
                    "request_hash": request_hash(JobRequest.model_validate(self.body), TARGET),
                    "payload": {"private": "pinned-input"}, "owner_token": "private-lease"}
        self.store = MagicMock()
        self.store.find_key = AsyncMock(return_value=self.row)
        self.store.get = AsyncMock(return_value=self.row)
        self.store.list = AsyncMock(return_value=[self.row])
        self.store.cancel = AsyncMock(return_value={**self.row, "status": "cancelled"})
        self.store.recover = AsyncMock()
        self.store.resume = AsyncMock(return_value=self.row)
        stack.enter_context(patch("api.routers.jobs.JobStore", return_value=self.store))
        self.client = stack.enter_context(TestClient(app))
        self.headers = {"Authorization": "Bearer " + self.token, "Idempotency-Key": "reviewed-request-1"}

    def test_submission_returns_same_job_without_executing_and_does_not_expose_payload_or_lease(self):
        with patch("core.job_worker.Worker.run_once", new_callable=AsyncMock) as worker:
            for _ in range(2):
                response = self.client.post("/jobs", json=self.body, headers=self.headers)
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json()["id"], IDENTITY)
                self.assertEqual(response.headers["location"], "/jobs/" + IDENTITY)
                self.assertNotIn("private", response.text)
            worker.assert_not_awaited()

    def test_jobs_enablement_protects_all_non_health_routes_even_without_sessions(self):
        self.assertEqual(self.client.get("/jobs").status_code, 401)
        self.assertEqual(self.client.get("/compat/tests").status_code, 401)
        self.assertEqual(self.client.get("/health").status_code, 200)
        with patch.dict(os.environ, {"SESSION_ADMIN_TOKEN": ""}):
            self.assertEqual(self.client.get("/jobs").status_code, 503)

    def test_contract_errors_are_safe_and_no_browser_actions_are_accepted(self):
        for override in [{"allow_ai": False}, {"url": "https://evil.example"}, {"kind": "site_scan"}]:
            response = self.client.post("/jobs", json={**self.body, **override}, headers=self.headers)
            self.assertEqual(response.status_code, 422)
            self.assertNotIn("evil.example", response.text)
        self.store.find_key.assert_not_awaited()

    def test_status_cancel_and_resume_are_explicit_and_scoped(self):
        response = self.client.get("/jobs/" + IDENTITY, headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("pinned-input", response.text)
        self.assertEqual(self.client.post(f"/jobs/{IDENTITY}/cancel", headers=self.headers,
                                         json={"confirm": False}).status_code, 422)
        self.store.cancel.assert_not_awaited()
        self.assertEqual(self.client.post(f"/jobs/{IDENTITY}/cancel", headers=self.headers,
                                         json={"confirm": True}).status_code, 200)
        self.assertEqual(self.client.post(f"/jobs/{IDENTITY}/resume", headers=self.headers,
                                         json={"confirm": True, "skip_uncertain": True}).status_code, 202)
        self.store.resume.assert_awaited_once()
        self.assertTrue(self.store.resume.await_args.kwargs["skip_uncertain"])

    def test_disabled_jobs_and_missing_records_do_not_start_work(self):
        with patch.dict(os.environ, {"ENABLE_BACKGROUND_JOBS": "false"}):
            self.assertEqual(self.client.get("/jobs", headers=self.headers).status_code, 403)
        self.store.get.return_value = None
        self.assertEqual(self.client.get("/jobs/" + IDENTITY, headers=self.headers).status_code, 404)

    def test_scan_scope_denial_returns_a_reason_code_without_queuing_work(self):
        self.store.find_key.return_value = None
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": "https://other.example"}):
            response = self.client.post("/jobs", json={"kind": "site_scan", "confirm_page_read": True}, headers=self.headers)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["code"], "scan_origin_not_authorized")
        self.store.enqueue.assert_not_called()
