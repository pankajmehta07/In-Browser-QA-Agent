import copy

import pytest

from backend.agent_v3 import AdaptiveAgent
from backend.tests.test_agent_v3_runtime import Ai, Browser, Store


class RevisionAi(Ai):
    async def generate(self, task, payload, schema, **kwargs):
        if "feedback" not in payload:
            return await super().generate(task, payload, schema, **kwargs)
        self.calls.append(task)
        draft = copy.deepcopy(payload["currentDraft"])
        draft["name"] = "Verify meaningful details"
        draft["expected"] = "The details heading is shown after opening the item"
        draft["expectationSource"] = "tester_requirement"
        return {"value": {"draft": draft, "summary": "Added an outcome-focused assertion."},
                "metadata": {"inputTokens": 20, "outputTokens": 20}}


@pytest.mark.asyncio
async def test_feedback_revises_only_selected_draft_retains_history_and_never_runs():
    store, ai = Store(), RevisionAi()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False, None)
    done = await agent.advance(session["id"])
    original = copy.deepcopy(done["cases"][0])
    original["savedTestId"] = "published-original"
    other = {**copy.deepcopy(original), "id": "other"}
    done["cases"] = [original, other]
    await store.put_record("page_agent", done["id"], done)
    runs_before = len(await store.list_records("run"))
    queued = await agent.request_refinement(done["id"], original["id"], "Check the outcome, not only the input.", original["intentDigest"])
    assert queued["status"] == "queued"
    revised = await agent.advance(done["id"])
    assert revised["status"] == "completed", revised.get("error")
    case = revised["cases"][0]
    assert case["id"] == original["id"]
    assert case["name"] == "Verify meaningful details"
    assert case["draft"]["expectationSource"] == "hypothesis"
    assert case["revisionHistory"][0]["draft"] == original["draft"]
    assert case["revisionHistory"][0]["savedTestId"] == "published-original"
    assert "lastRun" not in case and "savedTestId" not in case
    assert revised["cases"][1] == other
    assert len(await store.list_records("run")) == runs_before
    assert any(e["kind"] == "user" and "Check the outcome" in e["text"] for e in revised["events"])


@pytest.mark.asyncio
async def test_refinement_rejects_stale_feedback_active_work_and_secrets():
    store, ai = Store(), RevisionAi()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False, None)
    with pytest.raises(ValueError, match="Stop"):
        await agent.request_refinement(session["id"], "case", "Improve it", "digest")
    done = await agent.advance(session["id"])
    case = done["cases"][0]
    with pytest.raises(ValueError, match="changed"):
        await agent.request_refinement(session["id"], case["id"], "Improve it", "old")
    with pytest.raises(ValueError, match="credentials"):
        await agent.request_refinement(session["id"], case["id"], "password=private123", case["intentDigest"])


@pytest.mark.asyncio
async def test_provider_pause_preserves_feedback_and_resumes_without_exploration():
    from backend.ai_service import AiRateLimitError
    class PausingAi(RevisionAi):
        paused = False
        async def generate(self, task, payload, schema, **kwargs):
            if "feedback" in payload and not self.paused:
                self.paused = True
                raise AiRateLimitError(10)
            return await super().generate(task, payload, schema, **kwargs)
    store, ai = Store(), PausingAi()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False, None)
    done = await agent.advance(session["id"])
    case = done["cases"][0]
    await agent.request_refinement(session["id"], case["id"], "Improve outcome checks", case["intentDigest"])
    paused = await agent.advance(session["id"])
    assert paused["status"] == "waiting_for_provider"
    assert paused["cases"][0]["draft"] == case["draft"]
    paused["retryAt"] = 0
    await store.put_record("page_agent", session["id"], paused)
    done = await agent.advance(session["id"])
    assert done["status"] == "completed"
    assert len(done["cases"][0]["revisionHistory"]) == 1
    assert len(await store.list_records("run")) == 1


@pytest.mark.asyncio
async def test_refinement_api_queues_selected_case_and_returns_conflict_for_stale_digest():
    import httpx
    from backend.app import create_app
    from backend.page_agent import PageAgentService
    from backend.tests.test_page_agent_api import Jobs
    store, ai = Store(), RevisionAi()
    agent = AdaptiveAgent(store, ai, browser_factory=Browser)
    session = await agent.create("https://site.test/", "Test details", True, False, None)
    done = await agent.advance(session["id"])
    case = done["cases"][0]
    jobs = Jobs()
    app = create_app(store=store, jobs=jobs, page_agent_service=PageAgentService(store, ai), start_worker=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
        url = f'/agent/sessions/{session["id"]}/cases/{case["id"]}/refine'
        stale = await client.post(url, json={"feedback": "Improve it", "intentDigest": "old"})
        assert stale.status_code == 409
        accepted = await client.post(url, json={"feedback": "Improve it", "intentDigest": case["intentDigest"]})
        assert accepted.status_code == 202, accepted.text
        assert accepted.json()["status"] == "queued"
        assert jobs.calls == [("page_agent", {"sessionId": session["id"]})]
