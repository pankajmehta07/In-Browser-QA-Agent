"""Job-scoped Chromium reuse. Callers must create and close a fresh context."""
import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from functools import wraps

from playwright.async_api import async_playwright

_runtime = ContextVar('browserqa_browser_runtime', default=None)


class BrowserRuntime:
    def __init__(self):
        self.driver = None
        self.browsers = {}
        self.lock = asyncio.Lock()

    async def browser(self, options):
        key = tuple(sorted(options.items()))
        async with self.lock:
            if self.driver is None:
                self.driver = await async_playwright().start()
            browser = self.browsers.get(key)
            if browser is not None and not browser.is_connected():
                await browser.close()
                browser = None
            if browser is None:
                browser = await self.driver.chromium.launch(**options)
                self.browsers[key] = browser
            return browser

    async def close(self):
        try:
            for browser in self.browsers.values():
                try:
                    await browser.close()
                except Exception:
                    pass
        finally:
            if self.driver is not None:
                await self.driver.stop()


@asynccontextmanager
async def browser_scope():
    if _runtime.get() is not None:
        yield
        return
    runtime = BrowserRuntime()
    token = _runtime.set(runtime)
    try:
        yield
    finally:
        _runtime.reset(token)
        await runtime.close()


@asynccontextmanager
async def browser_session(**options):
    async with browser_scope():
        yield await _runtime.get().browser(options)


def reuse_browser(function):
    @wraps(function)
    async def wrapped(*args, **kwargs):
        async with browser_scope():
            return await function(*args, **kwargs)
    return wrapped
