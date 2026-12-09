import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from playwright.async_api import Error
from core.browser import launch_browser, close_browser


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.requests.append(self.path)
        self.server.last_cookie = self.headers.get("Cookie")
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", self.server.foreign_url)
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<h1>Session fixture</h1><script>window.auth=localStorage.getItem('auth')</script>")

    def log_message(self, *args):
        pass


@unittest.skipUnless(os.getenv("RUN_PLAN_BROWSER_TESTS") == "1", "Opt-in local Chromium")
class TargetSessionBrowserTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.servers = [ThreadingHTTPServer(("127.0.0.1", 0), Handler) for _ in range(2)]
        cls.threads = []
        for server in cls.servers:
            server.requests = []
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            cls.threads.append(thread)
        cls.origin = f"http://127.0.0.1:{cls.servers[0].server_port}"
        cls.foreign = f"http://127.0.0.1:{cls.servers[1].server_port}"
        cls.servers[0].foreign_url = cls.foreign

    @classmethod
    def tearDownClass(cls):
        for server, thread in zip(cls.servers, cls.threads):
            server.shutdown()
            server.server_close()
            thread.join()

    async def test_reuse_is_scoped_and_cross_port_requests_redirects_and_websockets_are_blocked(self):
        state = {"cookies": [{"name": "auth", "value": "private-cookie", "domain": "127.0.0.1", "path": "/",
            "expires": -1, "httpOnly": True, "secure": False, "sameSite": "Lax"}],
            "origins": [{"origin": self.origin, "localStorage": [{"name": "auth", "value": "private-local"}]}]}
        session = await launch_browser(storage_state=state, allowed_origin=self.origin)
        self.addAsyncCleanup(close_browser, session)
        await session.page.goto(self.origin)
        self.assertEqual(self.servers[0].last_cookie, "auth=private-cookie")
        self.assertEqual(await session.page.evaluate("window.auth"), "private-local")
        self.assertEqual((await session.page.context.cookies())[0]["value"], "private-cookie")
        foreign_requests = len(self.servers[1].requests)
        self.assertFalse(await session.page.evaluate("url => fetch(url).then(() => true).catch(() => false)", self.foreign))
        closed = await session.page.evaluate("url => new Promise(resolve => {const ws = new WebSocket(url); ws.onclose=()=>resolve(true); setTimeout(()=>resolve(false),2000)})",
                                              self.foreign.replace("http:", "ws:") + "/ws")
        self.assertTrue(closed)
        with self.assertRaises(Error):
            await session.page.goto(self.origin + "/redirect")
        self.assertEqual(len(self.servers[1].requests), foreign_requests)
        fresh = await launch_browser()
        try:
            await fresh.page.goto(self.origin)
            self.assertIsNone(await fresh.page.evaluate("window.auth"))
        finally:
            await close_browser(fresh)
