import pytest


@pytest.mark.asyncio
async def test_real_browser_contexts_do_not_share_storage():
    import os
    if os.getenv('QA_RUN_CLI_BROWSER') != '1':
        pytest.skip('Enable local browser integration checks with QA_RUN_CLI_BROWSER=1.')
    from backend.browser_runtime import browser_scope, browser_session
    async with browser_scope():
        async with browser_session(headless=True) as browser:
            first = await browser.new_context()
            await first.add_cookies([{'name': 'secret', 'value': 'one-run', 'url': 'https://example.com'}])
            assert await first.cookies()
            await first.close()
        async with browser_session(headless=True) as reused:
            assert reused is browser
            second = await reused.new_context()
            try:
                assert await second.cookies() == []
            finally:
                await second.close()


@pytest.mark.asyncio
async def test_scoped_browser_reuse_and_disconnect_replacement(monkeypatch):
    from backend import browser_runtime as runtime
    browsers, stops = [], []

    class Browser:
        connected = True
        closed = False

        def is_connected(self):
            return self.connected

        async def close(self):
            self.closed = True

    class Driver:
        chromium = None

        def __init__(self):
            self.chromium = self

        async def launch(self, **options):
            browser = Browser()
            browsers.append(browser)
            return browser

        async def stop(self):
            stops.append(True)

    class Manager:
        async def start(self):
            return Driver()

    monkeypatch.setattr(runtime, 'async_playwright', Manager)
    async with runtime.browser_scope():
        async with runtime.browser_session(headless=True) as first:
            pass
        async with runtime.browser_session(headless=True) as second:
            assert first is second and not first.closed
        first.connected = False
        async with runtime.browser_session(headless=True) as third:
            assert third is not first
        assert len(browsers) == 2
    assert all(browser.closed for browser in browsers)
    assert stops == [True]


@pytest.mark.asyncio
async def test_browser_scope_closes_on_cancellation(monkeypatch):
    import asyncio
    from backend import browser_runtime as runtime
    closed = []

    class Browser:
        def is_connected(self): return True
        async def close(self): closed.append('browser')

    class Driver:
        @property
        def chromium(self): return self
        async def launch(self, **kwargs): return Browser()
        async def stop(self): closed.append('driver')

    class Manager:
        async def start(self): return Driver()

    monkeypatch.setattr(runtime, 'async_playwright', Manager)
    with pytest.raises(asyncio.CancelledError):
        async with runtime.browser_scope():
            async with runtime.browser_session(headless=True):
                raise asyncio.CancelledError()
    assert closed == ['browser', 'driver']
