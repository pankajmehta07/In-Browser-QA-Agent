import unittest
import os
from unittest.mock import AsyncMock, patch

from core.scan_recheck import RecheckReference, run_recheck, prepare_recheck


class RecheckTests(unittest.IsolatedAsyncioTestCase):
    def test_admission_uses_only_current_exact_observed_rule_and_location(self):
        reference = RecheckReference(scan_id="00000000-0000-0000-0000-000000000001", revision=2, finding_id="observed")
        row = {"revision": 2, "report": {"version": 1, "findings": [{"id": "observed", "rule": "missing_title",
            "location": "https://staging.example/tasks", "recheckable": True}]}}
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": "https://staging.example"}):
            pinned = prepare_recheck(row, reference, "https://staging.example/")
            self.assertEqual(pinned["url"], "https://staging.example/tasks")
            self.assertEqual(pinned["rule"], "missing_title")
            with self.assertRaises(ValueError):
                prepare_recheck({**row, "revision": 3}, reference, "https://staging.example/")
            for change in [{"recheckable": False}, {"rule": "sql_error_indicator"}, {"location": "https://else.example/"}]:
                altered = {**row, "report": {"version": 1, "findings": [{**row["report"]["findings"][0], **change}]}}
                with self.subTest(change=change), self.assertRaises(ValueError):
                    prepare_recheck(altered, reference, "https://staging.example/")

    async def test_recheck_is_one_page_one_rule_and_keeps_source_provenance(self):
        pinned = {"url": "https://staging.example/", "rule": "missing_title", "reference": {"scan_id": "source", "revision": 2, "finding_id": "observed"}}
        saved = []
        async def save(report):
            saved.append(report)
        async def scan(target, limits, persist, progress):
            self.assertEqual(target, pinned["url"])
            self.assertEqual(limits.max_pages, 1)
            report = {"version": 1, "status": "partial", "pages": [{"location": target, "http_status": 200}], "diagnostics": {},
                "findings": [{"rule": "missing_language"}, {"rule": "missing_title"}]}
            await persist(report)
            return report
        with patch("core.scan_recheck.run_scan", side_effect=scan):
            result = await run_recheck(pinned, save, AsyncMock())
        self.assertEqual(result["outcome"], "observed_again")
        self.assertEqual([item["rule"] for item in result["findings"]], ["missing_title"])
        self.assertEqual(saved[-1]["source"], pinned["reference"])

    async def test_missing_signal_is_inconclusive_when_evidence_was_blocked(self):
        pinned = {"url": "https://staging.example/", "rule": "missing_title", "reference": {}}
        report = {"version": 1, "status": "partial", "pages": [], "diagnostics": {"private_address": 1}, "findings": []}
        with patch("core.scan_recheck.run_scan", new_callable=AsyncMock, return_value=report):
            result = await run_recheck(pinned, AsyncMock(), AsyncMock())
        self.assertEqual(result["outcome"], "inconclusive")

    async def test_observed_absence_is_not_reported_as_a_business_test_pass(self):
        pinned = {"url": "https://staging.example/", "rule": "missing_title", "reference": {}}
        report = {"version": 1, "status": "partial", "pages": [{"location": pinned["url"], "http_status": 200}], "diagnostics": {}, "findings": []}
        with patch("core.scan_recheck.run_scan", new_callable=AsyncMock, return_value=report):
            result = await run_recheck(pinned, AsyncMock(), AsyncMock())
        self.assertEqual(result["outcome"], "not_observed_on_recheck")
        self.assertNotIn("passed", str(result))

    async def test_job_submission_resolves_recheck_from_scoped_evidence_not_client_selectors(self):
        from core.jobs import JobRequest, submit
        identity = "00000000-0000-0000-0000-000000000001"
        body = JobRequest.model_validate({"kind": "site_scan", "confirm_page_read": True,
            "recheck": {"scan_id": identity, "revision": 2, "finding_id": "observed"}})
        store = type("Store", (), {"settings": object(), "find_key": AsyncMock(return_value=None), "enqueue": AsyncMock(return_value={"id": "queued"})})()
        row = {"revision": 2, "report": {"version": 1, "findings": [{"id": "observed", "rule": "missing_title",
            "location": "https://staging.example/tasks", "recheckable": True}]}}
        scans = type("Scans", (), {"get": AsyncMock(return_value=row)})()
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": "https://staging.example"}), \
             patch("stores.scan_store.ScanStore", return_value=scans):
            await submit(store, body, "recheck-1", "https://staging.example/")
        payload = store.enqueue.await_args.args[3]
        self.assertEqual(payload["recheck"]["url"], "https://staging.example/tasks")
        self.assertEqual(payload["recheck"]["rule"], "missing_title")
