import unittest
from unittest.mock import AsyncMock, patch

from core import jobs


TEST_ID = "00000000-0000-0000-0000-000000000001"


class JobContractTests(unittest.TestCase):
    def test_execution_requires_reviewed_pinned_selection_and_explicit_consent(self):
        valid = {"kind": "run", "tests": [{"test_id": TEST_ID, "revision": 1}], "confirm_execution": True}
        self.assertEqual(jobs.JobRequest.model_validate(valid).kind, "run")
        for override in [{"confirm_execution": False}, {"confirm_execution": "true"}, {"tests": []},
                         {"tests": [{"test_id": TEST_ID, "revision": 0}]}, {"url": "https://evil.example"}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                jobs.JobRequest.model_validate({**valid, **override})

    def test_workflow_generation_requires_page_read_and_provider_consent(self):
        valid = {"kind": "workflow_preview", "instruction": "Inspect login", "confirm_page_read": True, "allow_ai": True}
        self.assertEqual(jobs.JobRequest.model_validate(valid).kind, "workflow_preview")
        for override in [{"allow_ai": False}, {"confirm_page_read": False}, {"instruction": " "}, {"kind": "site_scan"}]:
            with self.subTest(override=override), self.assertRaises(ValueError):
                jobs.JobRequest.model_validate({**valid, **override})

    def test_request_identity_changes_with_revision_target_or_instruction(self):
        body = jobs.JobRequest.model_validate({"kind": "run", "tests": [{"test_id": TEST_ID, "revision": 1}], "confirm_execution": True})
        digest = jobs.request_hash(body, "https://staging.example/")
        self.assertNotEqual(digest, jobs.request_hash(body, "https://other.example/"))
        changed = body.model_copy(deep=True)
        changed.tests[0] = changed.tests[0].model_copy(update={"revision": 2})
        self.assertNotEqual(digest, jobs.request_hash(changed, "https://staging.example/"))


class JobSubmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_request_is_returned_without_reloading_a_deleted_revision(self):
        body = jobs.JobRequest.model_validate({"kind": "run", "tests": [{"test_id": TEST_ID, "revision": 1}], "confirm_execution": True})
        target = "https://staging.example/"
        previous = {"id": "existing", "request_hash": jobs.request_hash(body, target)}
        store = type("Store", (), {"find_key": AsyncMock(return_value=previous)})()
        with patch("core.jobs.prepare_saved_plan", new_callable=AsyncMock) as prepare:
            self.assertEqual(await jobs.submit(store, body, "request-1", target), previous)
        prepare.assert_not_awaited()

    async def test_reusing_a_key_for_different_work_is_a_conflict(self):
        body = jobs.JobRequest.model_validate({"kind": "run", "tests": [{"test_id": TEST_ID, "revision": 1}], "confirm_execution": True})
        store = type("Store", (), {"find_key": AsyncMock(return_value={"request_hash": "different"})})()
        with self.assertRaises(jobs.JobConflict):
            await jobs.submit(store, body, "request-1", "https://staging.example/")
