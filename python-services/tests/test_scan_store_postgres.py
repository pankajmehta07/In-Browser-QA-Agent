import uuid
import os
import unittest

from core.jobs import JobSettings
from stores.scan_store import ScanStore
import test_job_store_postgres as fixtures


@unittest.skipUnless(os.getenv("MIGRATION_TEST_ADMIN_DSN"), "Requires isolated PostgreSQL admin DSN")
class ScanStorePostgresTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.JobStorePostgresTests.asyncSetUp
    drop = fixtures.JobStorePostgresTests.drop
    query = fixtures.JobStorePostgresTests.query
    async def test_evidence_is_fenced_scoped_and_retained_after_job_interruption(self):
        await self.store.enqueue("scan-1", "a" * 64, "site_scan", {**fixtures.payload(0), "scan": {}})
        row = await self.store.claim()
        scans = ScanStore(self.store.settings)
        report = {"version": 1, "pages": [], "findings": [], "status": "partial"}
        self.assertIsNone(await scans.save(row["id"], uuid.uuid4(), report))
        self.assertEqual((await scans.save(row["id"], row["owner_token"], report))["revision"], 1)
        report["pages"].append({"location": "/fixture"})
        await scans.save(row["id"], row["owner_token"], report)
        fresh = ScanStore(JobSettings("service"))
        self.assertEqual((await fresh.get(row["id"]))["revision"], 2)
        self.assertIsNone(await ScanStore(JobSettings("other")).get(row["id"]))
        await self.query("UPDATE background_jobs SET lease_until=NOW()-INTERVAL '1 second'")
        await self.store.recover()
        self.assertIsNone(await scans.save(row["id"], row["owner_token"], report))
        saved = await fresh.get(row["id"])
        self.assertEqual(saved["job_status"], "interrupted")
        self.assertEqual(len(saved["report"]["pages"]), 1)

    async def test_cancelled_scan_cannot_replace_its_last_evidence(self):
        await self.store.enqueue("scan-1", "a" * 64, "site_scan", {**fixtures.payload(0), "scan": {}})
        row = await self.store.claim()
        scans = ScanStore(self.store.settings)
        report = {"version": 1, "pages": [], "findings": [], "status": "partial"}
        await scans.save(row["id"], row["owner_token"], report)
        await self.store.cancel(row["id"])
        self.assertIsNone(await scans.save(row["id"], row["owner_token"], report))
        self.assertEqual((await scans.get(row["id"]))["revision"], 1)

    async def test_authorized_probe_results_share_fenced_storage_without_changing_old_scans(self):
        await self.store.enqueue("probe-1", "a" * 64, "site_probe", {**fixtures.payload(0), "probe": {}})
        row = await self.store.claim()
        scans = ScanStore(self.store.settings)
        report = {"version": 1, "kind": "sql_error_probe", "pages": [], "findings": [], "status": "partial"}
        self.assertIsNotNone(await scans.save(row["id"], row["owner_token"], report))
        self.assertEqual((await scans.get(row["id"]))["report"]["kind"], "sql_error_probe")

    async def test_review_is_revision_bound_and_does_not_mutate_observed_report(self):
        await self.store.enqueue("scan-1", "a" * 64, "site_scan", {**fixtures.payload(0), "scan": {}})
        row = await self.store.claim()
        scans = ScanStore(self.store.settings)
        report = {"version": 1, "pages": [], "findings": [], "status": "partial"}
        await scans.save(row["id"], row["owner_token"], report)
        review = {"classification": "advisory", "review": {"summary": "Partial", "priorities": []}, "metadata": {}}
        self.assertIsNone(await scans.save_review(row["id"], 2, review))
        self.assertIsNotNone(await scans.save_review(row["id"], 1, review))
        saved = await scans.get(row["id"])
        self.assertEqual(saved["report"], report)
        self.assertEqual(saved["review_report_revision"], 1)
        await scans.save(row["id"], row["owner_token"], report)
        self.assertIsNone(await scans.save_review(row["id"], 1, review))
        self.assertEqual((await scans.get(row["id"]))["revision"], 2)
