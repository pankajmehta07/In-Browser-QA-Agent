import os
import unittest
from unittest.mock import AsyncMock, patch

from core.jobs import JobRequest, submit
from core.job_worker import Worker
import test_job_worker as fixtures


class ProbeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_disabled_or_unauthorized_probe_never_enters_queue(self):
        body = JobRequest.model_validate({"kind": "site_probe", "confirm_page_read": True,
            "probe": {"check": "sql_error_probe", "url": fixtures.TARGET + "search?q=sample", "parameter": "q", "authorized": True}})
        store = type("Store", (), {"find_key": AsyncMock(return_value=None), "enqueue": AsyncMock()})()
        with patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOWED_ORIGINS": fixtures.TARGET,
                                     "ENABLE_ACTIVE_CHECKS": "false"}), self.assertRaises(ValueError):
            await submit(store, body, "probe-1", fixtures.TARGET)
        store.enqueue.assert_not_awaited()

    async def test_probe_job_uses_separate_runner_and_fenced_evidence_not_saved_plan_engine(self):
        row = fixtures.job()
        row.update(kind="site_probe", checkpoint={})
        row["payload"]["probe"] = {"check": "sql_error_probe", "url": fixtures.TARGET + "search?q=sample", "parameter": "q", "authorized": True}
        store = fixtures.MemoryStore(row)
        scans = type("Scans", (), {"save": AsyncMock(return_value={"revision": 1})})()
        async def probe(target, options, save, progress):
            await save({"version": 1, "status": "partial", "pages": [], "findings": []})
            return {"status": "completed", "outcome": "no_error_indicator"}
        with patch.dict(os.environ, {"TARGET_APP_URL": fixtures.TARGET}), \
             patch("core.job_worker.ScanStore", return_value=scans), \
             patch("core.job_worker.run_probe", side_effect=probe), \
             patch("core.job_worker.execute_prepared_plan", new_callable=AsyncMock) as execute:
            await Worker(store).run_once()
        self.assertEqual(store.row["status"], "completed")
        self.assertEqual(store.row["result"]["operation"], "site_probe")
        scans.save.assert_awaited_once()
        execute.assert_not_awaited()
