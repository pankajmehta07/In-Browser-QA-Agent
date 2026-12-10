import os

import pytest
from playwright.async_api import async_playwright

from backend.page_agent import _approval_candidates
from backend.page_discovery import INVENTORY_JS, discover_page


@pytest.mark.skipif(os.getenv("QA_LIVE_DEMO") != "1", reason="requires the demo Vite server")
@pytest.mark.asyncio
async def test_saved_demo_session_discovers_projects_and_editor_controls():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto("http://127.0.0.1:5173/")
            await page.get_by_label("Password").fill("password123")
            await page.get_by_role("button", name="Login", exact=True).click()
            state = await context.storage_state()
        finally:
            await browser.close()
    result = await discover_page({"targetUrl": "http://127.0.0.1:5173/", "_storageState": state,
                                  "goal": "Go to Projects tab and create all possible test cases"})
    names = {item["name"] for item in result["controls"]}
    assert not result["authRequired"]
    assert "Projects" in names
    assert "Create Project" in names
    assert "Project Name" in names, (result["states"], result["coverage"])
    assert "Save Project" in names
    assert "Task Name" not in names
    assert "User Email" not in names
    assert result["targetPage"]["name"] == "Projects"
    assert {"create", "edit", "delete", "validation"} <= {item["id"] for item in result["features"]}
    assert len(result["controls"]) < 100
    assert result["states"]
    edit = next(item for item in result["controls"] if item["name"] == "Edit QA Agent MVP")
    assert [item["name"] for item in edit["path"]] == ["Projects"]
    approved = await discover_page({"targetUrl": "http://127.0.0.1:5173/projects", "_storageState": state}, approved=edit)
    assert any(item["name"] == "Project Name" for item in approved["controls"])


@pytest.mark.skipif(os.getenv("QA_LIVE_DEMO") != "1", reason="requires the demo Vite server")
@pytest.mark.asyncio
async def test_modal_inventory_excludes_background_project_actions():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            page = await browser.new_page()
            await page.goto("http://127.0.0.1:5173/")
            await page.get_by_label("Password").fill("password123")
            await page.get_by_role("button", name="Login", exact=True).click()
            await page.get_by_role("button", name="Create Project").first.click()
            snapshot = await page.evaluate(INVENTORY_JS)
            names = {item["name"] for item in snapshot["controls"]}
            assert "Project Name" in names
            assert "Edit QA Agent MVP" not in names
        finally:
            await browser.close()
