import os
import uuid

import pytest
from playwright.async_api import async_playwright

from backend.browser_runner import run_structured_test


@pytest.mark.skipif(os.getenv("QA_LIVE_DEMO") != "1", reason="requires the demo Vite server")
@pytest.mark.asyncio
async def test_disposable_project_create_assert_and_cleanup():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context()
            page = await context.new_page()
            await page.goto("http://127.0.0.1:5173/")
            await page.get_by_label("Password").fill("password123")
            await page.get_by_role("button", name="Login", exact=True).click()
            storage = await context.storage_state()
        finally:
            await browser.close()
    name = f"QA-Agent-{uuid.uuid4().hex[:12]}"
    result = await run_structured_test(
        [{"action": "check_visible", "target": name}],
        target_url="http://127.0.0.1:5173/projects", use_saved_session=True, storage_state=storage,
        setup_steps=[{"action": "goto", "target": "Projects"},
                     {"action": "click", "target": "Create Project"},
                     {"action": "type", "target": "Project Name", "value": name},
                     {"action": "click", "target": "Create Project"}],
        cleanup_steps=[{"action": "click", "target": f"Delete {name}"},
                       {"action": "check_hidden", "target": name}],
    )
    assert result["status"] == "passed", result.get("errorMessage") or result.get("cleanupError")
    assert any(step["phase"] == "cleanup" and step["status"] == "passed" for step in result["steps"])


@pytest.mark.skipif(os.getenv("QA_LIVE_DEMO") != "1", reason="requires the demo Vite server")
@pytest.mark.asyncio
async def test_required_name_and_status_progress_assertions_run_against_project_form():
    result = await run_structured_test([
        {"action": "clear", "target": "Project Name"},
        {"action": "check_invalid", "target": "Project Name"},
        {"action": "type", "target": "Project Name", "value": "Unsaved project"},
        {"action": "check_valid", "target": "Project Name"},
        {"action": "select", "target": "Project Owner", "value": "Maya Chen"},
        {"action": "set_range", "target": "Progress (%)", "value": "20"},
        {"action": "check_value", "target": "Progress (%)", "value": "20"},
        {"action": "select", "target": "Status", "value": "Complete"},
        {"action": "check_value", "target": "Progress (%)", "value": "100"},
        {"action": "check_disabled", "target": "Progress (%)"},
    ], target_url="http://127.0.0.1:5173/", headless=True,
        setup_steps=[{"action": "type", "target": "Password", "value": "password123"},
                     {"action": "click", "target": "Login"},
                     {"action": "click", "target": "Projects"},
                     {"action": "click", "target": "Create Project"}],
        cleanup_steps=[{"action": "press_escape"}])
    assert result["status"] == "passed", result.get("errorMessage")


@pytest.mark.skipif(os.getenv("QA_LIVE_DEMO") != "1", reason="requires the demo Vite server")
@pytest.mark.asyncio
async def test_typing_unknown_owner_explains_real_dropdown_options():
    result = await run_structured_test([
        {"action": "type", "target": "Project Owner", "value": "Test Owner"},
    ], target_url="http://127.0.0.1:5173/", headless=True,
        setup_steps=[{"action": "type", "target": "Password", "value": "password123"},
                     {"action": "click", "target": "Login"},
                     {"action": "click", "target": "Projects"},
                     {"action": "click", "target": "Create Project"}],
        cleanup_steps=[{"action": "press_escape"}])
    assert result["status"] == "failed"
    assert "Neev Badu" in result["errorMessage"]
    assert "Maya Chen" in result["errorMessage"]
    assert "dropdown" in result["errorMessage"]
