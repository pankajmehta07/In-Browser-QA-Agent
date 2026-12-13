import asyncio
from dataclasses import dataclass
from playwright.async_api import async_playwright, Browser, Page, Playwright, TimeoutError as PlaywrightTimeoutError

from utils.logger import log_info, log_success, log_error, log_warning
import os 
import subprocess
import sys


@dataclass
class BrowserSession:
    """
    Holds a live browser + page session.
    Always use the context manager so browser closes cleanly.
    """
    playwright: Playwright
    browser: Browser
    page: Page
    xvfb_process: subprocess.Popen | None = None

# Runs in every page before site scripts. Defuses common "devtools open" /
# automation detectors that warn, redirect, or block the page:
#   - navigator.webdriver: Playwright exposes it; many sites hard-block on it.
#   - console.clear spam: detectors wipe the console to hide their probes.
#   - getter/toString trap probes: detectors console.log an object whose
#     accessor fires when the console serializes it. Our console listener
#     keeps the CDP Runtime domain enabled, so serialization happens and the
#     site thinks DevTools is open. We drop such probe objects before logging.
_STEALTH_INIT_SCRIPT = """
(() => {
  try {
    Object.defineProperty(Navigator.prototype, "webdriver", {
      get: () => undefined,
      configurable: true,
    });
  } catch (e) {}

  try { console.clear = () => undefined; } catch (e) {}

  const isProbe = (arg) => {
    if (arg === null) return false;
    const type = typeof arg;
    if (type === "function") return Object.prototype.hasOwnProperty.call(arg, "toString");
    if (type !== "object") return false;
    if (arg instanceof RegExp || arg instanceof Date || arg instanceof Error) {
      return Object.prototype.hasOwnProperty.call(arg, "toString");
    }
    const descriptors = Object.getOwnPropertyDescriptors(arg);
    for (const key of Reflect.ownKeys(descriptors)) {
      if (typeof descriptors[key].get === "function") return true;
    }
    return Object.prototype.hasOwnProperty.call(arg, "toString");
  };

  for (const method of ["log", "debug", "info", "warn", "error", "table", "dir", "dirxml"]) {
    const original = console[method];
    if (typeof original !== "function") continue;
    console[method] = function (...args) {
      if (args.some(isProbe)) return undefined;
      return original.apply(this, args);
    };
  }
})();
"""


def start_xvfb(display: str = ":99") -> subprocess.Popen:
    """
    Start a virtual display using Xvfb.
    Required for headful mode inside Docker containers.
    """
    log_info(f"Starting Xvfb virtual display on {display}...")

    process = subprocess.Popen(
        ["Xvfb", display, "-screen", "0", "1280x720x24", "-ac"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # give Xvfb a moment to start
    import time
    time.sleep(1)

    log_success(f"Xvfb started (pid={process.pid}), DISPLAY={display}")

    return process


def stop_xvfb(process: subprocess.Popen):
    """
    Stop the Xvfb virtual display process.
    """
    try:
        process.terminate()
        process.wait(timeout=5)
        log_info("Xvfb stopped.")
    except Exception as error:
        log_warning(f"Error stopping Xvfb: {error}")


async def launch_browser(headless: bool = True, *, slow_mo: int = 0,
                         storage_state: dict | None = None, allowed_origin: str | None = None) -> BrowserSession:
    """
    Launch a Chromium browser and open a blank page.
    Returns a BrowserSession — caller is responsible for closing it.
    """
    xvfb_process = None
    browser_environment = None
    if type(slow_mo) is not int or not 0 <= slow_mo <= 2000:
        raise ValueError("slow_mo must be an integer from 0 to 2000 milliseconds")
    if storage_state is not None:
        from core.target_sessions import canonical_origin, validate_state, SessionError
        if allowed_origin is None or canonical_origin(allowed_origin) != allowed_origin:
            raise SessionError("Authenticated browser state requires its exact approved origin.")
        storage_state = validate_state(storage_state, allowed_origin)
    elif allowed_origin is not None:
        from urllib.parse import urlsplit
        from parser.test_configuration import TestConfiguration
        TestConfiguration(target_url=allowed_origin)
        parts = urlsplit(allowed_origin)
        if parts.path or parts.query or parts.fragment:
            raise ValueError("Anonymous browser scope requires an exact HTTP(S) origin.")

    if not headless and sys.platform.startswith("linux"):
        # check if a display is already available
        if not os.environ.get("DISPLAY"):
            xvfb_process = start_xvfb()
            browser_environment = {**os.environ, "DISPLAY": ":99"}
        else:
            log_info(f"Using existing DISPLAY={os.environ['DISPLAY']}")

    log_info(f"Launching Chromium ({'headful' if not headless else 'headless'})...")

    playwright = None
    try:
        playwright = await async_playwright().start()
        browser = await playwright.chromium.launch(
            headless=headless,
            slow_mo=slow_mo,
            **({"env": browser_environment} if browser_environment is not None else {}),
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage",
                  "--disable-blink-features=AutomationControlled"],
        )
        if storage_state is None and allowed_origin is None:
            page = await browser.new_page()
        else:
            context = await browser.new_context(storage_state=storage_state, service_workers="block", accept_downloads=False)
            async def scoped_request(route):
                try:
                    if storage_state is not None:
                        permitted = canonical_origin(route.request.url) == allowed_origin
                    else:
                        from core.plan_lifecycle import origin
                        permitted = origin(route.request.url) == origin(allowed_origin)
                except ValueError:
                    permitted = False
                if permitted:
                    try:
                        # continue_ may follow redirects without another route check.
                        # Never forward authenticated requests through a redirect.
                        response = await route.fetch(max_redirects=0, max_retries=0, timeout=10000)
                        if 300 <= response.status < 400 and response.status != 304:
                            await route.abort("blockedbyclient")
                        else:
                            await route.fulfill(response=response)
                    except Exception:
                        await route.abort("blockedbyclient")
                else:
                    await route.abort("blockedbyclient")
            await context.route("**/*", scoped_request)
            async def blocked_socket(socket):
                await socket.close(code=1008, reason="Authenticated sessions do not permit WebSockets")
            await context.route_web_socket("**/*", blocked_socket)
            page = await context.new_page()
        await page.add_init_script(_STEALTH_INIT_SCRIPT)
    except BaseException:
        if playwright is not None:
            try:
                await playwright.stop()
            except Exception:
                log_warning("Could not stop the failed browser driver.")
        if xvfb_process:
            stop_xvfb(xvfb_process)
        raise

    log_success("Browser launched successfully.")

    return BrowserSession(playwright=playwright, browser=browser, page=page, xvfb_process=xvfb_process,)


async def navigate_to(page: Page, url: str, timeout_ms: int = 30000, *, private: bool = False, raise_errors: bool = False) -> bool:
    """
    Navigate to a URL and wait for the document to become available.
    Returns True on success, False on failure.
    """
    log_info("Navigating to the authorized authenticated target." if private else f"Navigating to: {url}")

    try:
        await page.goto(url, wait_until="commit", timeout=timeout_ms)
        try:
            await page.wait_for_load_state(
                "domcontentloaded",
                timeout=min(timeout_ms, 10000),
            )
        except PlaywrightTimeoutError:
            log_warning("Document committed but DOMContentLoaded timed out; continuing.")

        await page.locator("body").wait_for(state="attached", timeout=5000)

        current_url = page.url
        title = await page.title()

        if private:
            log_success("Authenticated target document loaded; title and URL omitted.")
        else:
            log_success(f"Page loaded — Title: '{title}'")
            log_success(f"Final URL: {current_url}")

        return True

    except Exception as error:
        log_error("Authenticated target navigation failed." if private else f"Navigation failed: {error}")
        if raise_errors:
            raise
        return False


async def close_browser(session: BrowserSession):
    """
    Cleanly close browser and stop Playwright.
    """
    try:
        await session.browser.close()
        log_info("Browser closed.")
    except Exception as error:
        log_warning(f"Error while closing browser: {error}")

    finally:
        try:
            await session.playwright.stop()
        except Exception:
            log_warning("Could not stop the browser driver.")
        if session.xvfb_process:
            stop_xvfb(session.xvfb_process)


async def take_screenshot(page: Page, output_path: str) -> bool:
    """
    Take a full page screenshot and save it to output_path.
    Returns True on success, False on failure.
    """
    try:
        await page.screenshot(path=output_path, full_page=True)
        log_success(f"Screenshot saved: {output_path}")
        return True
    except Exception as error:
        log_error(f"Screenshot failed: {error}")
        return False
