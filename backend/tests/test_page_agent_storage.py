import os
import uuid

import pytest

from backend.page_agent import PageAgentService
from backend.storage import RecordStore


class DraftAi:
    api_key = "test"

    async def generate(self, *_args, **_kwargs):
        return {"value": {"summary": "Project creation can be checked.", "cases": [{
            "name": "Create a disposable project", "category": "Projects",
            "expected": "The new project is visible.", "setupSteps": [],
            "steps": [{"action": "click", "target": "Create Project"},
                      {"action": "type", "target": "Project Name", "value": "{{fixture_name}}"},
                      {"action": "click", "target": "Create Project"},
                      {"action": "check_visible", "target": "{{fixture_name}}"}],
            "cleanupSteps": [{"action": "click", "target": "Delete {{fixture_name}}"},
                             {"action": "check_hidden", "target": "{{fixture_name}}"}],
        }]}, "metadata": {"model": "mock"}}


@pytest.mark.asyncio
async def test_conversation_survives_service_restart_and_publishes_linked_test():
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    team = f"page-agent-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    async def discover(session, approved=None):
        return {"url": session["targetUrl"], "title": "Projects", "controls": [
            {"id": "create", "role": "button", "name": "Create Project", "record": "", "risk": "safe"},
            {"id": "name", "role": "textbox", "name": "Project Name", "record": "", "risk": "field"},
            {"id": "delete", "role": "button", "name": "Delete Apollo", "record": "Apollo", "risk": "write"}],
            "states": [], "coverage": {"status": "partial", "skipped": []}}
    try:
        await store.initialize()
        first = PageAgentService(store, DraftAi(), discover=discover)
        session = await first.create("http://127.0.0.1:5173/projects", "test Projects")
        initial = await first.advance(session["id"])
        assert initial["status"] == "completed"
        restarted = PageAgentService(store, DraftAi(), discover=discover)
        finished = await restarted.get(session["id"])
        assert finished["cases"][0]["status"] == "ready", finished["cases"][0]["reasons"]
        saved = await restarted.publish(session["id"], finished["cases"][0]["id"])
        assert saved["sourcePageAgentId"] == session["id"]
        assert saved["plan"]["cleanupSteps"][-1]["action"] == "check_hidden"
        assert (await restarted.get(session["id"]))["cases"][0]["savedTestId"] == saved["id"]
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM test_revisions WHERE team_id=$1", team)
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()
