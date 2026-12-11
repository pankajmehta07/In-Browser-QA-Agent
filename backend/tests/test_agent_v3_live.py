import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend.tests.test_agent_v3_runtime import Store


@pytest.fixture
def site():
    writes = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_POST(self):
            writes.append(self.path)
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(b"ok")
        def do_GET(self):
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "/details")
                self.end_headers()
                return
            if self.path == "/foreign":
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/blocked")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            if self.path == "/details":
                self.wfile.write(b"<title>Details</title><h1>Details</h1>")
            elif self.path == "/records":
                self.wfile.write(b'''<h1>Records</h1><form aria-label="New record" onsubmit="event.preventDefault();createRecord()">
                    <label>Record name<input id="record-name" required></label><button>Add record</button></form>
                    <ul aria-label="Records" id="records"></ul><script>
                    async function createRecord(){const name=document.querySelector('#record-name').value;
                      await fetch('/create',{method:'POST'}); const row=document.createElement('li');row.dataset.recordId='new-id';
                      const label=document.createElement('strong');label.textContent=name;row.append(label);
                      const button=document.createElement('button');button.textContent='Delete '+name;
                      button.onclick=async()=>{await fetch('/delete',{method:'POST'});row.remove()};row.append(button);
                      document.querySelector('#records').append(row)}
                    </script>''')
            else:
                self.wfile.write(b'''<title>Catalog</title><h1>Catalog</h1><a href="/details">Details</a>
                    <form role="search" aria-label="Catalog search" onsubmit="event.preventDefault();document.querySelector('#results').textContent='Useful book'">
                    <label>Search<input type="search"></label><button>Find</button></form>
                    <ul aria-label="Results"><li id="results">No search</li></ul>
                    <button onclick="fetch('/write',{method:'POST'})">Save</button>''')
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", writes
    server.shutdown()
    server.server_close()
    thread.join()


class SearchAi:
    api_key = "mock"
    models = {"workflow": "mock-planner", "parse": "mock-explorer"}
    async def generate(self, task, payload, schema, **kwargs):
        return {"value": {"objectives": ["Search results"], "cases": [{
            "name": "Search for a book", "expected": "Useful book appears", "objectives": ["Search results"],
            "steps": [{"action": "type", "target": {"name": "Search", "role": "textbox"}, "value": "book"},
                {"action": "click", "target": {"name": "Find", "role": "button"}}],
            "assertions": [{"action": "check_contains", "target": {"name": "Results", "role": "list"}, "value": "Useful book"}]
        }], "complete": True}, "metadata": {"inputTokens": 10, "outputTokens": 10}}


@pytest.mark.asyncio
async def test_public_search_runs_real_browser_and_preserves_unconfirmed_outcome(site):
    from backend.agent_v3 import AdaptiveAgent
    agent, store = None, Store()
    agent = AdaptiveAgent(store, SearchAi())
    session = await agent.create(site[0], "Test search", True, False, None)
    result = await agent.advance(session["id"])
    assert result["status"] == "completed", result.get("error")
    run = result["cases"][0]["lastRun"]
    assert run["status"] == "passed", run
    assert run["experimental"] and not run["expectationConfirmed"]
    assert run.get("trace")
    assert len({j["stateId"] for j in result["journal"]}) > 1
    assert result["objectives"][0]["status"] == "executed"
    assert site[1] == []


@pytest.mark.asyncio
async def test_api_post_exceptions_and_redirects_are_enforced_before_dispatch(site):
    from backend.agent_v3_browser import AdaptiveBrowser
    from backend.agent_v3_contracts import AuthorizationScope
    target, writes = site
    api = target.replace("127.0.0.1", "localhost")
    async with AdaptiveBrowser(target, authorization=AuthorizationScope(navigationOrigins=[target], apiOrigins=[api],
            readPostEndpoints=[api + "/query"])) as browser:
        await browser.page.evaluate("""async url => {
            await fetch(url+'/query',{method:'POST'});
            await fetch(url+'/write',{method:'POST'}).catch(()=>{});
        }""", api)
        assert writes == ["/query"]
        assert any(b["reason"] == "write_request_blocked" for b in browser.blocked)
        await browser.visit(target + "/redirect")
        assert browser.page.url == target + "/details"
        with pytest.raises(Exception):
            await browser.visit(target + "/foreign")
        assert any("redirect" in b["reason"] for b in browser.blocked)


@pytest.mark.asyncio
async def test_scope_denies_save_without_sending_a_write(site):
    from backend.agent_v3_browser import AdaptiveBrowser
    from backend.agent_v3_contracts import AuthorizationScope
    async with AdaptiveBrowser(site[0], authorization=AuthorizationScope(navigationOrigins=[site[0]])) as browser:
        state = await browser.observe()
        save = next(c for c in state["controls"] if c["name"] == "Save")
        with pytest.raises(ValueError, match="authorized"):
            await browser.act({"action": "click", "value": ""}, save)
        assert site[1] == []


@pytest.mark.asyncio
async def test_authorized_creation_establishes_ownership_before_optional_cleanup(site):
    from backend.agent_v3 import AdaptiveAgent
    class CreationAi(SearchAi):
        async def generate(self, *args, **kwargs):
            return {"value": {"cases": [{"name": "Create independent record", "expected": "The exact record appears",
                "steps": [{"action": "type", "target": {"name": "Record name", "role": "textbox"}, "value": "{{fixture_name}}"},
                    {"action": "click", "target": {"name": "Add record", "role": "button"}}],
                "assertions": [{"action": "check_visible", "target": {"name": "{{fixture_name}}", "role": "generic"}}],
                "cleanupSteps": [{"action": "click", "target": {"name": "Delete {{fixture_name}}", "role": "button"}, "recordBinding": "fixture_name"}]
            }], "complete": True}, "metadata": {"inputTokens": 10, "outputTokens": 10}}
    agent = AdaptiveAgent(Store(), CreationAi())
    session = await agent.create(site[0] + "/records", "Create an independent record", True, False,
        {"authorization": {"profile": "workflow"}})
    result = await agent.advance(session["id"])
    run = result["cases"][0]["lastRun"]
    assert run["testStatus"] == "passed", run
    assert run["cleanupStatus"] == "passed", run
    assert site[1] == ["/create", "/delete"]
