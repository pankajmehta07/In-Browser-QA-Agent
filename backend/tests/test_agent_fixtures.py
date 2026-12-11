"""Independent executable oracles for the synthetic benchmark's seeded defects."""
import threading
from http.server import ThreadingHTTPServer

import pytest

from backend.agent_evaluation import FixtureHandler, manifest


@pytest.fixture(scope='module')
def fixture_origin():
    server = ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{server.server_port}'
    server.shutdown(); server.server_close(); thread.join()


@pytest.mark.asyncio
@pytest.mark.parametrize('app,bug', [(app['id'], bug) for app in manifest()['applications'] for bug in app['bugs']])
async def test_seeded_bug_changes_known_fixture_outcome(fixture_origin, app, bug):
    from backend.agent_browser import BrowserObserver
    async with BrowserObserver(f'{fixture_origin}/{app}') as browser:
        page = browser.page
        async def outcome():
            if bug == 'required':
                field = {'inventory': '#name', 'booking': '#arrival', 'signin': '#email', 'portal': '#account'}[app]
                return await page.locator(field).evaluate('el=>el.checkValidity()')
            if app == 'inventory':
                await page.get_by_role('button', name='Receive stock').click()
                await page.get_by_label('Item label').fill('Disposable stock')
                await page.get_by_role('button', name='Receive', exact=True).click()
                await page.get_by_role('button', name='Remove Disposable stock').click()
                return await page.locator('#items li').count()
            if app == 'board':
                await page.get_by_label('New work item').fill('Disposable work')
                await page.get_by_role('button', name='Queue work').click()
                if bug == 'filter':
                    await page.locator('#filter').select_option(label='Completed')
                    return await page.locator('article').is_visible()
                await page.get_by_role('button', name='Rename Disposable work').click()
                await page.get_by_label('Updated label').fill('Updated work')
                await page.get_by_role('button', name='Apply label').click()
                return await page.locator('article h2').inner_text()
            if app == 'basket':
                if bug == 'total':
                    await page.get_by_label('Quantity').fill('2')
                    return await page.locator('#total').inner_text()
                await page.get_by_role('button', name='Remove Notebook').click()
                return await page.locator('#item').is_visible()
            if app == 'booking':
                await page.locator('#room').select_option(label='Twin')
                return await page.locator('#quote').inner_text()
            if app == 'articles':
                await page.get_by_label('Find an article').fill('unmatched-query')
                if bug == 'empty': return await page.locator('#empty').inner_text()
                await page.get_by_role('button', name='Reset query').click()
                return await page.get_by_label('Find an article').input_value()
            if app == 'directory':
                if bug == 'page': await page.get_by_role('button', name='Next results').click()
                else:
                    await page.get_by_role('combobox', name='Topic').click()
                    await page.get_by_role('option', name='Engineering').click()
                return await page.locator('#entries').inner_text()
            if app == 'signin':
                await page.get_by_role('button', name='Reveal password').click()
                return await page.locator('#password').get_attribute('type')
            await page.get_by_label('Account name').fill('qa-partner')
            await page.get_by_label('Access phrase').fill('fixture-only')
            await page.get_by_role('button', name='Continue to workspace').click()
            await page.get_by_role('button', name='End session').click()
            return await page.locator('#access').is_visible()
        healthy = await outcome()
        await browser.visit(f'{fixture_origin}/{app}?bug={bug}')
        seeded = await outcome()
        assert healthy != seeded, f'{app}/{bug} must have a reproducible distinct outcome'
