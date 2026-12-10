import copy
import os
import unittest
from unittest.mock import AsyncMock, patch

from core.job_worker import Worker
import test_job_worker as fixtures


class ScanWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_scan_uses_durable_queue_and_persists_before_returning_a_reference(self):
        row = fixtures.job()
        row.update(kind="site_scan", checkpoint={})
        row["payload"]["scan"] = {"max_pages": 1}
        store = fixtures.MemoryStore(row)
        scans = type("Scans", (), {"save": AsyncMock(return_value={"revision": 1})})()
        report = {"version": 1, "status": "partial", "pages": [], "findings": []}
        async def inspect(target, options, save, progress):
            await save(copy.deepcopy(report))
            await progress({"stage": "inspecting", "pages": 0})
            return report
        with patch.dict(os.environ, {"TARGET_APP_URL": fixtures.TARGET}), \
             patch("core.job_worker.ScanStore", return_value=scans), \
             patch("core.job_worker.run_scan", side_effect=inspect), \
             patch("core.job_worker.execute_prepared_plan", new_callable=AsyncMock) as execute:
            await Worker(store).run_once()
        self.assertEqual(store.row["status"], "completed")
        self.assertEqual(store.row["result"]["scan_id"], "job-id")
        self.assertEqual(store.row["result"]["status"], "partial")
        scans.save.assert_awaited_once()
        execute.assert_not_awaited()
        self.assertFalse(await Worker(store).run_once())

    async def test_lost_scan_lease_stops_without_calling_saved_plan_execution(self):
        row = fixtures.job()
        row.update(kind="site_scan", checkpoint={})
        row["payload"]["scan"] = {}
        store = fixtures.MemoryStore(row)
        scans = type("Scans", (), {"save": AsyncMock(return_value=None)})()
        async def inspect(target, options, save, progress):
            await save({"version": 1})
            self.fail("A lost lease must stop before observation")
        with patch.dict(os.environ, {"TARGET_APP_URL": fixtures.TARGET}), \
             patch("core.job_worker.ScanStore", return_value=scans), \
             patch("core.job_worker.run_scan", side_effect=inspect):
            await Worker(store).run_once()
        self.assertEqual(store.row["status"], "interrupted")
