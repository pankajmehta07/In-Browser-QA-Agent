"""Cancellation around real Playwright actions on an owned loopback fixture."""

import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import AsyncMock, patch

from core.browser import close_browser
from core.job_worker import Worker
from test_job_worker import MemoryStore, job


HTML = b'''<h1>Job fixture</h1><button onclick="const r=new XMLHttpRequest();r.open('POST','/write',false);r.send()">Save</button>
<button onclick="const r=new XMLHttpRequest();r.open('POST','/cleanup',false);r.send()">Cleanup</button>'''


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(HTML)
    def do_POST(self):
        self.server.writes.append(self.path)
        self.send_response(200)
        self.end_headers()
    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("RUN_PLAN_BROWSER_TESTS") == "1", "Opt-in local Chromium fixture")
class JobBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_after_a_real_write_stops_future_steps_closes_browser_and_does_not_replay(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        server.writes = []
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        target = f"http://127.0.0.1:{server.server_port}/"
        row = job()
        row["payload"]["target"] = target
        row["payload"]["units"][0]["snapshot"]["plan"]["steps"].append({"action": "click", "target": "Cleanup"})
        store = MemoryStore(row)
        async def control(identity, owner):
            store.row["cancel_requested"] = bool(server.writes)
            return {"cancel_requested": store.row["cancel_requested"]}
        store.pulse = control
        try:
            with patch.dict(os.environ, {"TARGET_APP_URL": target, "ENABLE_SAVED_PLAN_RUNS": "true", "QA_HEADLESS": "true", "QA_SLOW_MO": "0"}), \
                 patch("core.saved_plan.close_browser", new_callable=AsyncMock, wraps=close_browser) as close, \
                 patch("core.saved_plan.save_run", new_callable=AsyncMock) as persist:
                await Worker(store).run_once()
                self.assertFalse(await Worker(store).run_once())
            self.assertEqual(server.writes, ["/write"])
            self.assertEqual(store.row["status"], "cancelled")
            self.assertEqual(store.row["checkpoint"]["units"][0]["state"], "started")
            close.assert_awaited_once()
            persist.assert_not_awaited()
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
