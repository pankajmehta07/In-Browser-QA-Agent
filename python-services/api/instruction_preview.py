"""Observe one configured page and draft a plan; never execute generated steps."""

import asyncio
import os
from dataclasses import replace
from urllib.parse import urlsplit, urlunsplit

from fastapi import HTTPException

from core import browser
from core.ai_service import AiError
from core.saved_plan import _origin
from extractors import accessibility
from parser.workflow import plan_workflow


async def preview_instruction(instruction):
    target = os.getenv("TARGET_APP_URL", "http://127.0.0.1:5173/")
    try:
        origin = _origin(target)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail="Review the server-configured target before previewing") from exc
    session = await browser.launch_browser(headless=True)
    try:
        if not await browser.navigate_to(session.page, target) or _origin(session.page.url) != origin:
            raise HTTPException(status_code=409, detail="The configured page could not be inspected within its origin")
        snapshot = await accessibility.extract_accessibility_tree(session.page)
        if snapshot is None:
            raise HTTPException(status_code=503, detail="Page controls could not be inspected")
        nodes = [node for node in snapshot.nodes if node.visible and isinstance(node.name, str) and 0 < len(node.name) <= 200][:100]
        headings = [text.strip() for text in await session.page.get_by_role("heading").all_text_contents()
                    if text.strip() and len(text.strip()) <= 200][:20]
        title = (await session.page.title())[:200]
        if _origin(session.page.url) != origin or _origin(snapshot.url) != origin:
            raise HTTPException(status_code=409, detail="Page origin changed during inspection")
        parsed_url = urlsplit(snapshot.url)
        compact = replace(snapshot, nodes=nodes, total_count=len(nodes),
                          url=urlunsplit((parsed_url.scheme, parsed_url.netloc, parsed_url.path, "", "")))
        try:
            return await asyncio.wait_for(plan_workflow(
                instruction, nodes, headings, compact.url, title), timeout=45)
        except AiError:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Planning was unavailable or returned an invalid plan; no test actions were executed") from exc
    finally:
        await browser.close_browser(session)
