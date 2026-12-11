"""Capture a user-approved browser session for one website origin."""

import argparse
import asyncio
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from backend.browser_runner import normalize_target_url
from backend.storage import RecordStore
from backend.target_policy import assert_target_allowed


async def capture(target_url, *, chromium_only=False):
    target_url = await assert_target_allowed(normalize_target_url(target_url))
    parts = urlsplit(target_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    store = RecordStore()
    await store.initialize()
    try:
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=False, channel=None if chromium_only else "chrome")
            try:
                context = await browser.new_context(viewport={"width": 1280, "height": 850})
                page = await context.new_page()
                await page.goto(target_url, wait_until="domcontentloaded")
                print(f"Sign in to {origin} in the opened browser.")
                await asyncio.to_thread(input, "When signed in, press Enter here to save this session: ")
                await store.put_secret(f"session:{origin}", await context.storage_state())
                print(f"Saved encrypted session for {origin}.")
            finally:
                await browser.close()
    finally:
        await store.close()


def main():
    parser = argparse.ArgumentParser(description="Set up a local browser session for a website you own or may test.")
    parser.add_argument("target_url")
    parser.add_argument("--chromium", action="store_true", help="Use bundled Chromium instead of installed Chrome")
    args = parser.parse_args()
    asyncio.run(capture(args.target_url, chromium_only=args.chromium))


if __name__ == "__main__":
    main()
