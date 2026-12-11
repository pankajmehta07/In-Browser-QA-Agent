"""Opt-in verification with the configured provider and the local demo only."""

import os
import uuid
from pathlib import Path

import pytest
from dotenv import load_dotenv
from playwright.async_api import async_playwright

from backend.ai_service import AiService
from backend.execution import execute_suite
from backend.page_agent import PageAgentService
from backend.storage import RecordStore


@pytest.mark.skipif(os.getenv("QA_LIVE_LLM") != "1", reason="uses the configured AI token budget")
@pytest.mark.asyncio
async def test_named_page_drafts_real_feature_cases_and_runs_representative_suite(monkeypatch):
    load_dotenv(Path(__file__).resolve().parents[2] / "server" / ".env")
    if not os.getenv("GROQ_API_KEY"):
        pytest.skip("No AI provider key configured")
    monkeypatch.setenv("QA_HEADLESS", "true")
    store = RecordStore(team_id=f"agent-verification-{uuid.uuid4()}")
    ai_store = RecordStore()
    try:
        await store.initialize()
        await ai_store.initialize()
        async with async_playwright() as playwright:
            browser = await playwright.chromium.launch(headless=True)
            try:
                context = await browser.new_context()
                page = await context.new_page()
                await page.goto("http://127.0.0.1:5173/")
                await page.get_by_label("Password").fill("password123")
                await page.get_by_role("button", name="Login", exact=True).click()
                await store.put_secret("session:http://127.0.0.1:5173", await context.storage_state())
            finally:
                await browser.close()
        service = PageAgentService(store, AiService(ai_store))
        session = await service.create("http://127.0.0.1:5173/",
            "Go to Projects Tab and create all possible test cases", use_saved_session=True)
        completed = await service.advance(session["id"])
        assert completed["understandingVersion"] == 3
        owner = next(item for item in completed["elementModel"] if item["name"] == "Project Owner")
        assert owner["kind"] == "dropdown" and owner["purpose"]
        assert "select" in owner["actions"] and "type" not in owner["actions"]
        assert completed["targetPage"]["name"] == "Projects"
        assert len(completed["cases"]) >= len(completed["features"])
        assert not completed.get("pending") or completed["pending"]["kind"] != "permission"
        chosen = []
        for feature in ("create", "edit", "delete", "validation"):
            cases = [item for item in completed["cases"] if item["featureId"] == feature and item["status"] == "ready"]
            print(f"{feature}: {len(cases)} runnable drafts")
            assert cases, [(item["name"], item["reasons"]) for item in completed["cases"] if item["featureId"] == feature]
            selected = cases[0]
            assert selected["setupSteps"][0] == {"action": "click", "target": "Projects"}
            chosen.append((await service.publish(session["id"], selected["id"]))["id"])
        result = await execute_suite({"testIds": chosen, "useSavedSession": True, "reruns": 1}, store)
        for item in result["tests"]:
            print(item["name"], item["status"], item["result"].get("errorMessage"), item["result"].get("cleanupError"))
        assert result["status"] == "passed"
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM test_revisions WHERE team_id=$1", store.team_id)
        await pool.execute("DELETE FROM records WHERE team_id=$1", store.team_id)
        await pool.execute("DELETE FROM teams WHERE id=$1", store.team_id)
        await store.close()
        await ai_store.close()
