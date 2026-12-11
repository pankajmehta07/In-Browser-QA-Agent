import pytest

from backend.agent_browser import BrowserObserver
from backend.agent_inspection import inspection_allowed
from backend.tests.test_agent_browser import controlled_site


@pytest.mark.asyncio
async def test_names_candidates_and_effective_submit(controlled_site):
    async with BrowserObserver(controlled_site[0]) as browser:
        await browser.page.evaluate('''() => document.body.insertAdjacentHTML('beforeend', `
          <form><input type="submit" value="Send request"><button></button></form>
          <button id="opener">Open panel</button><div role="textbox" contenteditable="true" aria-label="Notes"></div>
          <article><strong>Example record</strong><a href="/detail">View record</a></article>` )''')
        state = await browser.observe()
        controls = {c['name']: c for c in state['controls']}
        assert controls['Send request']['role'] == 'button'
        assert controls['Send request']['submit']
        assert any(c.get('unnamed') and c['role'] == 'button' for c in state['controls'])
        assert controls['Notes']['role'] == 'textbox'
        assert not controls['Open panel']['submit']
        assert inspection_allowed({'action': 'click', 'inspectionIntent': 'inspect_form'}, controls['Open panel'], controlled_site[0])
        assert inspection_allowed({'action': 'click', 'inspectionIntent': 'navigate'}, controls['View record'], controlled_site[0])


@pytest.mark.asyncio
async def test_dense_inventory_preserves_forms_and_reports_omissions(controlled_site):
    async with BrowserObserver(controlled_site[0]) as browser:
        await browser.page.evaluate('''() => {
          document.body.innerHTML = '<table><tbody>' + '<tr><td>Decoration</td></tr>'.repeat(260) + '</tbody></table>' +
            '<label>Required title<input required></label><button>Open editor</button>';
        }''')
        state = await browser.observe()
        assert {'Required title', 'Open editor'} <= {c['name'] for c in state['controls']}
        assert len(state['controls']) == 200
        counts = state['observationMetadata']['frames'][0]
        assert counts['beforeFiltering'] > counts['retained']
        assert counts['omittedByCap'] > 0


@pytest.mark.asyncio
async def test_immutable_snapshots_group_volatile_text_but_not_constraints(controlled_site):
    async with BrowserObserver(controlled_site[0]) as browser:
        await browser.page.evaluate("document.body.insertAdjacentHTML('beforeend','<p id=volatile>Clock 1</p>')")
        first = await browser.observe()
        await browser.page.locator('#volatile').evaluate("el=>el.textContent='Clock 2'")
        second = await browser.observe()
        assert first['id'] != second['id']
        assert first['structuralKey'] == second['structuralKey']
        await browser.page.get_by_role('button', name='Details', exact=True).evaluate('el=>el.disabled=true')
        third = await browser.observe()
        assert third['structuralKey'] != second['structuralKey']
        assert first['observationVersion'] == 3
        assert 'settled' in first['observationMetadata']


@pytest.mark.asyncio
async def test_semantic_locator_survives_unrelated_sibling_insertion(controlled_site):
    async with BrowserObserver(controlled_site[0]) as browser:
        first = await browser.observe()
        details = next(c for c in first['controls'] if c['name'] == 'Details')
        await browser.page.evaluate("document.body.insertAdjacentHTML('afterbegin','<button>Unrelated</button>')")
        await browser.act({'action': 'click', 'value': ''}, details)
        assert await browser.page.locator('dialog').is_visible()


@pytest.mark.asyncio
async def test_same_named_control_on_different_route_is_stale(controlled_site):
    from backend.agent_browser import StaleControlError
    async with BrowserObserver(controlled_site[0]) as browser:
        state = await browser.observe()
        control = next(c for c in state['controls'] if c['name'] == 'Details')
        await browser.visit(controlled_site[0] + 'next?view=other#tab')
        with pytest.raises(StaleControlError):
            await browser.act({'action': 'click', 'value': ''}, control)


@pytest.mark.asyncio
async def test_redirect_policy_checks_each_hop_and_method(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.delenv('OIDC_ISSUER', raising=False)
    class Route:
        def __init__(self, method='GET', destination='/ok'):
            self.request = SimpleNamespace(url='https://test.example/start', method=method, resource_type='document', headers={})
            self.destination, self.calls, self.aborted = destination, [], False
        async def fetch(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return SimpleNamespace(status=302, headers={'location': self.destination})
            return SimpleNamespace(status=200, headers={})
        async def fulfill(self, **kwargs): self.fulfilled = kwargs['response'].status
        async def abort(self): self.aborted = True
    browser = BrowserObserver('https://test.example/', read_posts=['/start'])
    allowed = Route(); await browser._guard(allowed)
    assert not allowed.aborted and len(allowed.calls) == 1 and allowed.fulfilled == 302
    external = Route(destination='https://elsewhere.example/'); await browser._guard(external)
    assert external.aborted and len(external.calls) == 1
    mutation = Route(method='POST'); await browser._guard(mutation)
    assert mutation.aborted and len(mutation.calls) == 1


@pytest.mark.asyncio
async def test_hosted_redirect_to_private_address_is_rejected(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv('OIDC_ISSUER', 'https://issuer.example')
    checked = []
    async def check(url):
        checked.append(url)
        if url.endswith('/private'): raise ValueError('private_address_blocked')
    monkeypatch.setattr('backend.agent_browser.assert_public_destination', check)
    class Route:
        request = SimpleNamespace(url='https://test.example/start', method='GET', resource_type='document', headers={})
        calls = 0
        aborted = False
        async def fetch(self, **kwargs):
            self.calls += 1
            return SimpleNamespace(status=302, headers={'location': '/private'})
        async def fulfill(self, **kwargs): pass
        async def abort(self): self.aborted = True
    browser = BrowserObserver('https://test.example/')
    route = Route(); await browser._guard(route)
    assert route.aborted and route.calls == 1 and checked[-1].endswith('/private')


@pytest.mark.asyncio
async def test_browser_redirect_preserves_destination_url(controlled_site):
    async with BrowserObserver(controlled_site[0] + 'redirect') as browser:
        assert browser.page.url == controlled_site[0] + 'frame'
        state = await browser.observe()
        assert state['navigationUrl'].endswith('/frame')


@pytest.mark.asyncio
@pytest.mark.parametrize('path,reason', [('redirect-loop', 'redirect_hop_limit'), ('redirect-two', 'cross_origin_redirect_blocked')])
async def test_browser_redirect_chain_is_guarded_at_every_hop(controlled_site, path, reason):
    browser = BrowserObserver(controlled_site[0] + path)
    with pytest.raises(Exception):
        async with browser: pass
    assert any(item['reason'] == reason for item in browser.blocked)
