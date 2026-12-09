from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

import os

from core.browser import close_browser, launch_browser, start_xvfb


class BrowserLifecycleTests(IsolatedAsyncioTestCase):
    async def test_linux_virtual_display_does_not_leave_stale_global_environment(self):
        process = SimpleNamespace(pid=42)
        with patch.dict(os.environ), patch("core.browser.subprocess.Popen", return_value=process), \
             patch("time.sleep"):
            os.environ.pop("DISPLAY", None)
            start_xvfb()
            self.assertIsNone(os.environ.get("DISPLAY"))

    async def test_linux_headed_browser_receives_its_display_in_launch_environment(self):
        engine = SimpleNamespace(chromium=SimpleNamespace(launch=AsyncMock(
            return_value=SimpleNamespace(new_page=AsyncMock(return_value=SimpleNamespace(add_init_script=AsyncMock()))))), stop=AsyncMock())
        with patch.dict(os.environ), patch("core.browser.sys.platform", "linux"), \
             patch("core.browser.start_xvfb", return_value=SimpleNamespace(pid=42)), \
             patch("core.browser.async_playwright", return_value=SimpleNamespace(start=AsyncMock(return_value=engine))):
            os.environ.pop("DISPLAY", None)
            await launch_browser(headless=False)
        self.assertEqual(engine.chromium.launch.await_args.kwargs.get("env", {}).get("DISPLAY"), ":99")

    async def test_visible_windows_browser_does_not_require_xvfb(self):
        engine = SimpleNamespace(chromium=SimpleNamespace(launch=AsyncMock(
            return_value=SimpleNamespace(new_page=AsyncMock(return_value=SimpleNamespace(add_init_script=AsyncMock()))))), stop=AsyncMock())
        with patch("core.browser.async_playwright", return_value=SimpleNamespace(start=AsyncMock(return_value=engine))), \
             patch("core.browser.sys.platform", "win32"), patch("core.browser.start_xvfb") as xvfb:
            await launch_browser(headless=False, slow_mo=125)
        xvfb.assert_not_called()
        self.assertFalse(engine.chromium.launch.await_args.kwargs["headless"])
        self.assertEqual(engine.chromium.launch.await_args.kwargs["slow_mo"], 125)

    async def test_failed_launch_stops_driver(self):
        engine = SimpleNamespace(chromium=SimpleNamespace(launch=AsyncMock(side_effect=RuntimeError("Missing executable"))), stop=AsyncMock())
        starter = SimpleNamespace(start=AsyncMock(return_value=engine))
        with patch("core.browser.async_playwright", return_value=starter):
            with self.assertRaises(RuntimeError):
                await launch_browser()
        engine.stop.assert_awaited_once()

    async def test_browser_close_failure_does_not_skip_driver_stop(self):
        session = SimpleNamespace(browser=SimpleNamespace(close=AsyncMock(side_effect=RuntimeError("Already disconnected"))),
                                  playwright=SimpleNamespace(stop=AsyncMock()), xvfb_process=None)
        await close_browser(session)
        session.playwright.stop.assert_awaited_once()
