from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from backend.external_active import run_external_active_check


@pytest.fixture
def active_page():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = b'''<!doctype html><title>Test</title><h1>Test</h1>
            <form><label>Email <input required name="email"></label><button>Submit</button></form>
            <button type="button" onclick="document.querySelector('#result').hidden=false">Show details</button>
            <p id="result" hidden>More information</p>'''
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.asyncio
async def test_external_required_field_check_does_not_submit(active_page):
    scope = {"authorizedOrigin": active_page[:-1], "allowedActions": ["form_validation"]}
    result = await run_external_active_check("form_validator", active_page, scope)
    assert result["applicable"] is True
    assert result["findings"] == []
    assert "not submitted" in result["coverageNote"].lower()


@pytest.mark.asyncio
async def test_external_button_click_requires_visible_change(active_page):
    scope = {"authorizedOrigin": active_page[:-1], "allowedActions": ["button_click"],
             "buttonName": "Show details", "expectedText": "More information"}
    result = await run_external_active_check("button_click_checker", active_page, scope)
    assert result["applicable"] is True
    assert result["findings"] == []


@pytest.mark.asyncio
async def test_external_submit_button_is_not_clicked(active_page):
    scope = {"authorizedOrigin": active_page[:-1], "allowedActions": ["button_click"],
             "buttonName": "Submit", "expectedText": "Saved"}
    with pytest.raises(ValueError, match="non-submit button"):
        await run_external_active_check("button_click_checker", active_page, scope)
