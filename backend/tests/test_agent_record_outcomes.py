import pytest
from backend.agent_browser import BrowserObserver
from backend.tests.test_agent_browser import controlled_site


@pytest.mark.asyncio
async def test_record_outcomes_match_exact_names_only_inside_observed_container(controlled_site):
    async with BrowserObserver(controlled_site[0]) as browser:
        await browser.page.evaluate("document.body.innerHTML='<ul id=records style=min-height:2px></ul><p>Outside record</p>'")
        state = await browser.observe()
        # An empty, unnamed list is evidence, not an invented future record selector.
        container = next(c for c in state['controls'] if c['role'] == 'list')
        step = dict(action='check_hidden', value='', recordOutcomeBinding='custom', boundOutcomeName='Outside record')
        await browser.act(step, container)
        await browser.page.locator('#records').evaluate("el=>el.innerHTML='<li>My record</li>'")
        await browser.act({**step, 'action': 'check_visible', 'boundOutcomeName': 'My record'}, container)
        await browser.act({**step, 'boundOutcomeName': 'My'}, container)
        await browser.page.locator('#records').evaluate("el=>el.innerHTML+='<li>My record</li>'")
        with pytest.raises(ValueError, match='unique'):
            await browser.act({**step, 'action': 'check_visible', 'boundOutcomeName': 'My record'}, container)


@pytest.fixture
def record_site():
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_): pass
        def do_GET(self):
            self.send_response(200); self.send_header('Content-Type', 'text/html'); self.end_headers()
            self.wfile.write(b'''<form id="create"><label>Title<input name="title" required></label><button>Create record</button></form>
              <ul id="records" aria-label="Records"></ul><script>
              function add(name) { const row=document.createElement('li'); const strong=document.createElement('strong'); strong.textContent=name;
                const button=document.createElement('button'); button.textContent='Delete '+name; button.onclick=()=>row.remove(); row.append(strong,button); document.querySelector('#records').append(row); }
              add('Existing'); document.querySelector('form').onsubmit=e=>{e.preventDefault(); add(e.target.title.value); e.target.reset();};
              </script>''')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    yield f'http://127.0.0.1:{server.server_port}/'
    server.shutdown(); server.server_close(); thread.join()


@pytest.mark.asyncio
@pytest.mark.parametrize('create', [True, False])
async def test_ownership_requires_creation_then_exact_record_verification(record_site, monkeypatch, create):
    from backend.agent_contracts import digest
    from backend.agent_runner import execute_grounded
    from backend.tests.test_agent_execution import RunStore
    monkeypatch.setenv('QA_HEADLESS', 'true')
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', record_site.rstrip('/'))
    async with BrowserObserver(record_site) as browser:
        state = await browser.observe()
    refs = {c['name']: c for c in state['controls']}
    def step(name, action, **extra):
        return dict(stateId=state['id'], controlRef=refs[name]['id'], action=action, value='', **extra)
    title = 'Disposable record' if create else 'Existing'
    case = dict(name='Fixture isolation', category='Records', expected='Only owned fixtures may be deleted',
        expectationSource='observed', requirementId='', evidence=[state['id']], prerequisites=[],
        testData=[dict(name='custom', value=title)], setupSteps=[],
        steps=[{**step('Title', 'type'), 'value': '{{custom}}'}, step('Create record', 'click')] if create else [step('Records', 'check_visible')],
        assertions=[step('Records', 'check_visible', recordOutcomeBinding='custom')],
        cleanupSteps=[step('Delete Existing', 'click', recordBinding='custom')])
    plan = dict(agentVersion=2, case=case, graph=dict(states=[state], edges=[], skipped=[]), requirements=[], allowWrites=True, readPostPaths=[])
    plan['digest'] = digest(plan)
    result = await execute_grounded(dict(id='fixture-trial', plan=plan, targetUrl=record_site), {}, RunStore())
    assert result['testStatus'] == 'passed'
    assert result['cleanupStatus'] == ('passed' if create else 'failed')
