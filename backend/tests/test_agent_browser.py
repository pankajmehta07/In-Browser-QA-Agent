import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


@pytest.fixture
def controlled_site():
    writes = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_POST(self):
            writes.append(self.path); self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def do_GET(self):
            if self.path in {'/redirect', '/redirect-loop', '/redirect-two', '/redirect-external'}:
                self.send_response(302)
                self.send_header('Location', {'/redirect': '/frame', '/redirect-loop': '/redirect-loop',
                    '/redirect-two': '/redirect-external', '/redirect-external': 'http://127.0.0.1:1/blocked'}[self.path])
                self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers()
            if self.path == "/frame":
                self.wfile.write(b'<label>Frame value<input id="frame-field" required></label>'); return
            self.wfile.write(b'''<h1>Catalog</h1><a href="/next">More results</a>
                <button aria-haspopup="dialog" onclick="document.querySelector('dialog').showModal()">Details</button>
                <dialog><h2>Details</h2><label>Owner<select><option value="a">Ada</option></select></label></dialog>
                <label>Password<input type="password" value="do-not-export"></label><div id="host"></div>
                <iframe src="/frame"></iframe><script>
                document.querySelector('#host').attachShadow({mode:'open'}).innerHTML='<button>Shadow control</button>';
                </script>''')
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    yield f"http://127.0.0.1:{server.server_port}/", writes
    server.shutdown(); server.server_close(); thread.join()


@pytest.mark.asyncio
async def test_observer_collects_frames_shadow_and_new_modal_state_without_secret_values(controlled_site):
    from backend.agent_browser import BrowserObserver
    url, writes = controlled_site
    async with BrowserObserver(url) as browser:
        first = await browser.observe()
        assert {"Catalog", "Shadow control", "Frame value"} <= {c["name"] for c in first["controls"]}
        assert "do-not-export" not in str(first)
        control = next(c for c in first["controls"] if c["name"] == "Details")
        await browser.act({"action": "click", "value": ""}, control)
        second = await browser.observe()
        assert second["id"] != first["id"]
        owner = next(c for c in second["controls"] if c["name"] == "Owner")
        assert owner["options"][0]["value"] == "a"
        await browser.page.evaluate("fetch('/write', {method:'POST'}).catch(()=>{})")
        await browser.page.wait_for_timeout(50)
        assert writes == []
        assert any(item["reason"] == "write_request_blocked" for item in browser.blocked)


@pytest.mark.asyncio
async def test_stale_control_cannot_be_clicked_after_name_changes(controlled_site):
    from backend.agent_browser import BrowserObserver
    url, _ = controlled_site
    async with BrowserObserver(url) as browser:
        state = await browser.observe(); control = next(c for c in state["controls"] if c["name"] == "Details")
        await browser.page.get_by_role("button", name="Details", exact=True).evaluate("el=>el.textContent='Different action'")
        with pytest.raises(ValueError, match="changed|unique|observed"):
            await browser.act({"action": "click", "value": ""}, control)


@pytest.mark.asyncio
async def test_outcome_text_and_custom_menu_items_are_observed(controlled_site):
    from backend.agent_browser import BrowserObserver
    async with BrowserObserver(controlled_site[0]) as browser:
        await browser.page.evaluate("""() => {
            document.body.insertAdjacentHTML('beforeend', '<p role="status">Saved successfully</p><output>Total: 42</output><div role="menuitem">Next page</div><ul><li>Search result guide</li></ul><p>Page 1</p>');
        }""")
        state = await browser.observe()
        controls = {c['name']: c for c in state['controls']}
        assert controls['Saved successfully']['role'] == 'status'
        assert controls['Total: 42']['role'] == 'status'
        assert controls['Next page']['role'] == 'menuitem'
        assert controls['Search result guide']['role'] == 'listitem'
        assert controls['Page 1']['role'] == 'paragraph'
        with pytest.raises(AssertionError):
            await browser.act({'action': 'check_hidden', 'value': ''}, controls['Saved successfully'])


@pytest.mark.asyncio
async def test_read_post_exception_does_not_allow_other_write_paths(controlled_site):
    from backend.agent_browser import BrowserObserver
    async with BrowserObserver(controlled_site[0], read_posts=['/query']) as browser:
        await browser.page.evaluate("""async () => {
            await fetch('/query', {method:'POST'});
            await fetch('/write', {method:'POST'}).catch(()=>{});
        }""")
        assert controlled_site[1] == ['/query']


@pytest.mark.asyncio
async def test_public_static_assets_do_not_enable_cross_origin_api_calls(monkeypatch):
    from types import SimpleNamespace
    from backend.agent_browser import BrowserObserver
    checked = []
    async def public_only(url): checked.append(url)
    monkeypatch.setattr('backend.agent_browser.assert_public_destination', public_only)
    class Route:
        def __init__(self, kind):
            self.request = SimpleNamespace(url='https://cdn.example/asset', method='GET', resource_type=kind,
                headers={'authorization': 'private', 'cookie': 'private', 'accept': '*/*'})
            self.aborted, self.fetched = False, None
        async def fetch(self, **kwargs): self.fetched = kwargs; return SimpleNamespace(status=200)
        async def fulfill(self, **kwargs): pass
        async def abort(self): self.aborted = True
    browser = BrowserObserver('https://staging.example/')
    image = Route('image'); await browser._guard(image)
    assert image.fetched is not None and not image.aborted
    assert 'cookie' not in image.fetched['headers'] and 'authorization' not in image.fetched['headers']
    api = Route('fetch'); await browser._guard(api)
    assert api.aborted and api.fetched is None
    assert checked == ['https://cdn.example/asset']
