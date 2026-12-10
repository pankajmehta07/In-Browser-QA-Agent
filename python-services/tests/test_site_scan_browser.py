import asyncio
import copy
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch

from core.site_scan import run_scan, ScanOptions


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.reads.append(self.path)
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/next")
            self.end_headers()
            return
        if self.path == "/cross":
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest")
            self.end_headers()
            return
        if self.path == "/loop":
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        html = '''<!doctype html><html><head><title>Fixture</title></head><body>
        <a href="/next?token=do-not-persist">Next</a><a href="/third">Third</a>
        <a href="/logout">Log out</a><a href="https://else.example/">Outside</a>
        <button></button><input type="submit" aria-label="Submit"><input type="password" aria-label="Password">
        <script>fetch('/write',{method:'POST',body:'never-dispatch'}).catch(()=>{});
        fetch('https://else.example/private').catch(()=>{});</script></body></html>'''
        self.wfile.write(html.encode())
    def do_POST(self):
        self.server.writes.append(self.path)
        self.send_response(200)
        self.end_headers()
    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("RUN_PLAN_BROWSER_TESTS") == "1", "Opt-in owned Chromium fixture")
class ScanBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.reads, self.server.writes = [], []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.target = f"http://127.0.0.1:{self.server.server_port}/"
        self.patch = patch.dict(os.environ, {"ENABLE_SITE_ANALYSIS": "true", "SCAN_ALLOW_LOOPBACK": "true",
                                              "SCAN_ALLOWED_ORIGINS": self.target})
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.snapshots = []
    async def asyncTearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
    async def save(self, report):
        self.snapshots.append(copy.deepcopy(report))

    async def test_bounded_crawl_persists_each_page_and_never_submits_forms_or_leaks_queries(self):
        report = await run_scan(self.target, ScanOptions(max_pages=2), self.save, AsyncMock())
        self.assertEqual(len(report["pages"]), 2)
        self.assertGreaterEqual(len(self.snapshots), 4)
        self.assertEqual(self.server.writes, [])
        self.assertNotIn("/logout", self.server.reads)
        self.assertIn("write_method_blocked", report["diagnostics"])
        self.assertIn("cross_origin_dependency", report["diagnostics"])
        self.assertNotIn("do-not-persist", str(report))
        self.assertTrue(report["pages"][0]["authentication_hint"])
        self.assertTrue(any(f["rule"] == "missing_accessible_name" for f in report["findings"]))
        self.assertEqual(report["status"], "partial")

    async def test_safe_redirect_is_followed_but_cross_origin_redirect_is_not(self):
        report = await run_scan(self.target + "redirect", ScanOptions(max_pages=1), self.save, AsyncMock())
        self.assertTrue(report["pages"][0]["location"].endswith("/next"))
        blocked = await run_scan(self.target + "cross", ScanOptions(max_pages=1), self.save, AsyncMock())
        self.assertEqual(blocked["pages"][0]["status"], "unobserved")
        self.assertIn("cross_origin_dependency", blocked["diagnostics"])
        self.assertEqual(blocked["findings"], [])

    async def test_redirect_loop_is_bounded_and_observation_failure_is_not_a_bug(self):
        report = await run_scan(self.target + "loop", ScanOptions(max_pages=1), self.save, AsyncMock())
        self.assertLessEqual(report["requests"], 11)
        self.assertIn("redirect_limit", report["diagnostics"])
        self.assertEqual(report["findings"], [])

    async def test_cancellation_keeps_completed_checkpoint_and_stops_next_page(self):
        async def save(report):
            await self.save(report)
            if len(report["pages"]) == 1:
                raise asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await run_scan(self.target, ScanOptions(), save, AsyncMock())
        self.assertEqual(len(self.snapshots[-1]["pages"]), 1)
        self.assertEqual(self.server.reads, ["/"])
        self.assertEqual(self.server.writes, [])
