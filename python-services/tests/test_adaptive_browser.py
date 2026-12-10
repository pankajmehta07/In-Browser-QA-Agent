import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs
from unittest.mock import patch

from core.adaptive_browser import AdaptiveBrowser
from core.agent_browser import StaleControlError


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.reads.append(self.path)
        self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.end_headers()
        self.wfile.write(b'''<h1>Catalog</h1><form role="search" method="post" action="/query">
          <label>Query<input name="q" type="search"></label><button>Search</button></form>
          <form method="post" action="/api/items"><label>Name<input name="name"></label><button>Create</button></form>
          <ul aria-label="Records"><li>Existing</li></ul>
          <script>fetch('/api/items',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"name":"Owned"}'}).catch(()=>{});</script>''')
    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        self.server.writes.append((self.path, raw))
        if getattr(self.server, 'redirect_post', False):
            self.send_response(302); self.send_header('Location', '/after-write'); self.end_headers(); return
        self.send_response(201); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.end_headers()
        self.wfile.write(b'<h1>Results</h1><ul aria-label="Records"><li>Owned result</li></ul>')
    def log_message(self, *args): pass


@unittest.skipUnless(os.getenv('RUN_PLAN_BROWSER_TESTS') == '1', 'Owned Chromium fixture')
class AdaptiveBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.writes, self.server.reads = [], []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True); self.thread.start()
        self.target = f'http://127.0.0.1:{self.server.server_port}/'
        self.env = patch.dict(os.environ, {'ENABLE_ADAPTIVE_AGENT': 'true', 'ENABLE_PAGE_AGENT': 'true',
            'AGENT_ALLOWED_ORIGINS': self.target, 'AGENT_ALLOW_LOOPBACK': 'true'})
        self.env.start(); self.addCleanup(self.env.stop)
    async def asyncTearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join()

    def scope(self, write=False):
        return {'profile': 'workflow' if write else 'browse', 'navigationOrigins': [self.target],
            'writes' if write else 'readPosts': [{'endpoint': self.target + ('api/items' if write else 'query'),
                'payload': {'name': 'Owned'} if write else {'q': 'needle'}, 'purpose': 'create' if write else 'search'}]}

    async def control(self, browser, name, role):
        return next(control for control in (await browser.observe())['controls'] if control['name'] == name and control['role'] == role)

    async def test_exact_scoped_search_post_and_fresh_navigation_with_no_background_write(self):
        async with AdaptiveBrowser(self.target, authorization=self.scope()) as browser:
            control = await self.control(browser, 'Query', 'textbox')
            await browser.act({'action': 'type', 'value': 'needle'}, control)
            submit = await self.control(browser, 'Search', 'button')
            await browser.act({'action': 'click', 'value': ''}, submit)
            result = await browser.observe()
            self.assertTrue(any(c['name'] == 'Results' for c in result['controls']))
            self.assertEqual(len(browser.gateway.receipts), 1)
            self.assertFalse(browser.gateway.receipts[0]['ownershipEstablished'])
        self.assertEqual(len(self.server.writes), 1)
        self.assertEqual(parse_qs(self.server.writes[0][1].decode()), {'q': ['needle']})

    async def test_workflow_profile_requires_exact_payload_and_one_armed_dispatch(self):
        async with AdaptiveBrowser(self.target, authorization=self.scope(write=True)) as browser:
            name = await self.control(browser, 'Name', 'textbox')
            await browser.act({'action': 'type', 'value': 'Owned'}, name)
            await browser.act({'action': 'click', 'value': ''}, await self.control(browser, 'Create', 'button'))
            self.assertEqual(len(browser.gateway.receipts), 1)
            self.assertTrue(browser.gateway.blocked.get('unarmed_post'))
        self.assertEqual(len(self.server.writes), 1)

    async def test_changed_live_form_cannot_transfer_scope_and_wrong_body_is_blocked(self):
        async with AdaptiveBrowser(self.target, authorization=self.scope()) as browser:
            submit = await self.control(browser, 'Search', 'button')
            await browser.page.evaluate("document.querySelector('form').action='/other'")
            with self.assertRaises(StaleControlError): await browser.act({'action': 'click', 'value': ''}, submit)
        self.assertEqual(self.server.writes, [])
        async with AdaptiveBrowser(self.target, authorization=self.scope()) as browser:
            try: await browser.act({'action': 'click', 'value': ''}, await self.control(browser, 'Search', 'button'))
            except Exception: pass
            self.assertTrue(browser.gateway.blocked.get('exact_request_not_authorized'))
        self.assertEqual(self.server.writes, [])

    async def test_post_redirect_is_not_followed_or_replayed(self):
        self.server.redirect_post = True
        async with AdaptiveBrowser(self.target, authorization=self.scope(write=True)) as browser:
            await browser.act({'action': 'type', 'value': 'Owned'}, await self.control(browser, 'Name', 'textbox'))
            try: await browser.act({'action': 'click', 'value': ''}, await self.control(browser, 'Create', 'button'))
            except Exception: pass
            self.assertTrue(browser.gateway.blocked.get('post_redirect_outcome_uncertain'))
        self.assertEqual(len(self.server.writes), 1)
        self.assertNotIn('/after-write', self.server.reads)
