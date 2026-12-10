import os
import threading
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from core.agent_browser import BrowserObserver, StaleControlError
from core.agent_contracts import AgentOptions, ExplorationLimit


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.reads.append(self.path)
        self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.end_headers()
        if self.path == "/frame":
            self.wfile.write(b'<label>Frame value<input required></label>'); return
        self.wfile.write(b'''<h1>Catalog</h1><a href="/next?page=1#first">Results</a>
        <button onclick="document.querySelector('dialog').showModal()">Details</button>
        <dialog><h2>Details</h2><label>Owner<select><option value="a">Ada</option><option value="b">Bo</option></select></label></dialog>
        <label>Password<input type="password" value="never-export-this"></label><div id="host"></div>
        <iframe src="/frame"></iframe><script>document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<button>Shadow control</button>';
        fetch('/write',{method:'POST'}).catch(()=>{});</script>''')
    def do_POST(self):
        self.server.writes.append(self.path); self.send_response(200); self.end_headers()
    def log_message(self, *args): pass


@unittest.skipUnless(os.getenv("RUN_PLAN_BROWSER_TESTS") == "1", "Owned Chromium fixture")
class ObserverTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.reads, self.server.writes = [], []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.target = f"http://127.0.0.1:{self.server.server_port}/"
        self.environment = patch.dict(os.environ, {"ENABLE_PAGE_AGENT": "true", "AGENT_ALLOWED_ORIGINS": self.target, "AGENT_ALLOW_LOOPBACK": "true"})
        self.environment.start(); self.addCleanup(self.environment.stop)
    async def asyncTearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()

    async def test_frames_shadow_dialogs_and_option_contracts_without_secret_values_or_writes(self):
        async with BrowserObserver(self.target) as browser:
            first = await browser.observe()
            self.assertTrue({"Catalog", "Frame value", "Shadow control"} <= {control["name"] for control in first["controls"]})
            self.assertNotIn("never-export-this", str(first))
            opener = next(control for control in first["controls"] if control["name"] == "Details")
            self.assertEqual(opener["type"], "button")
            await browser.act({"action": "click", "value": ""}, opener, inspection_intent="inspect_form")
            second = await browser.observe()
            self.assertNotEqual(first["id"], second["id"])
            owner = next(control for control in second["controls"] if control["name"] == "Owner")
            self.assertEqual(len(owner["options"]), 2)
            self.assertTrue(owner["options"][0]["ref"].startswith("@option:"))
            self.assertTrue(browser.gateway.blocked.get("write_method_blocked"))
        self.assertEqual(self.server.writes, [])

    async def test_stale_attempt_reserves_allowance_and_recovery_cannot_bypass_action_limit(self):
        async with BrowserObserver(self.target, options=AgentOptions(maxActions=1)) as browser:
            snapshot = await browser.observe()
            opener = next(control for control in snapshot["controls"] if control["name"] == "Details")
            await browser.page.evaluate("document.querySelector('button').remove()")
            with self.assertRaises(StaleControlError):
                await browser.act({"action": "click", "value": ""}, opener, inspection_intent="inspect_form")
            self.assertEqual(browser.attempts, 1)
            with self.assertRaises(ExplorationLimit):
                await browser.visit(self.target)
        self.assertEqual(self.server.writes, [])

    async def test_changed_link_destination_invalidates_snapshot_and_live_contract(self):
        async with BrowserObserver(self.target) as browser:
            first = await browser.observe()
            link = next(control for control in first['controls'] if control['name'] == 'Results')
            await browser.page.evaluate("document.querySelector('a').href='/different?page=2'")
            second = await browser.observe()
            self.assertNotEqual(first['id'], second['id'])
            self.assertNotEqual(first['structuralKey'], second['structuralKey'])
            with self.assertRaises(StaleControlError):
                await browser.act({'action': 'click', 'value': ''}, link, inspection_intent='navigate')
        self.assertFalse(any('/different' in value for value in self.server.reads))

    async def test_real_browser_orchestration_saves_journey_and_drafts_without_writes(self):
        from test_agent_orchestration import MemoryStore
        from core.agent_orchestrator import Orchestrator
        from core.agent_sessions import CreateSession
        store = MemoryStore(CreateSession(goal='Test Results', confirmPageRead=True,
                                          options=AgentOptions(maxDepth=1, maxActions=4)))
        job = {'id': store.row['id'], 'owner_token': uuid.uuid4(), 'payload': {'target': self.target}}
        result = await Orchestrator(store, job).run()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(len(store.row['data']['graph']['edges']), 1)
        self.assertTrue(store.row['data']['cases'])
        self.assertTrue(any(path.startswith('/next') for path in self.server.reads))
        self.assertEqual(self.server.writes, [])
