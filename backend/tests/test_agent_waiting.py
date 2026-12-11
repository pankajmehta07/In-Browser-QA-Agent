import copy
import time

import httpx
import pytest

from backend.ai_service import AiService, AiRateLimitError
from backend.agent_v2 import GeneralizedAgent
from backend.jobs import JobService
from backend.tests.test_page_agent import MemoryStore
from backend.tests.test_agent_pipeline import PipelineAi, FakeBrowser
from backend.tests.test_jobs import MemoryStore as QueueStore


class LimitedAi(PipelineAi):
    def __init__(self, role="agent_plan", daily=False):
        super().__init__()
        self.role, self.attempts, self.daily = role, 0, daily

    async def generate(self, task, payload, schema, **kwargs):
        if task == self.role:
            self.attempts += 1
            if self.attempts == 1:
                raise AiRateLimitError(47, "daily" if self.daily else "rate")
        return await super().generate(task, payload, schema, **kwargs)


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["agent_plan", "agent_critic"])
async def test_long_rate_limit_is_durable_wait_and_resumes_after_restart(role):
    store, ai = MemoryStore(), LimitedAi(role)
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
    stopped = await agent.advance(session["id"])
    assert stopped["status"] == "waiting_for_provider"
    assert stopped["retryAt"] > time.time() + 40
    assert "error" not in stopped
    assert stopped["stage"] == "design"
    if role == "agent_critic": assert stopped["candidateBatch"]
    attempts = ai.attempts
    resumed_agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    early = await resumed_agent.advance(session["id"])
    assert early["status"] == "waiting_for_provider"
    assert ai.attempts == attempts
    early["retryAt"] = time.time() - 1
    await store.put_record("page_agent", session["id"], early)
    done = await resumed_agent.advance(session["id"])
    assert done["status"] == "completed"
    assert len(done["cases"]) == 1
    assert not done.get("retryAt")
    assert [task for task, _ in ai.calls].count("agent_explore") == 1
    assert [task for task, _ in ai.calls].count("agent_plan") == 1


@pytest.mark.asyncio
async def test_daily_limit_does_not_schedule_automatic_retry():
    agent = GeneralizedAgent(MemoryStore(), LimitedAi(daily=True), browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"])
    assert result["status"] == "failed"
    assert "daily" in result["error"]
    assert not result.get("retryAt")


class WaitingQueue(QueueStore):
    async def list_records(self, kind, limit):
        return [copy.deepcopy(v) for (k, _), v in self.records.items() if k == kind][:limit]


@pytest.mark.asyncio
async def test_due_wait_is_requeued_once_after_worker_restart():
    store = WaitingQueue()
    store.records[("page_agent", "due")] = {"id": "due", "agentVersion": 2,
        "status": "waiting_for_provider", "retryAt": time.time() - 1, "providerWaitId": "wait-1"}
    store.records[("page_agent", "future")] = {"id": "future", "agentVersion": 2,
        "status": "waiting_for_provider", "retryAt": time.time() + 60}
    store.records[("page_agent", "cancelled")] = {"id": "cancelled", "agentVersion": 2,
        "status": "cancelled", "retryAt": time.time() - 1}
    calls = []
    async def dispatch(kind, data):
        calls.append((kind, data))
        store.records[("page_agent", "due")]["status"] = "completed"
        return {"status": "completed"}
    await JobService(store, dispatch).resume_waiting_agents()
    await JobService(store, dispatch).resume_waiting_agents()
    assert len([k for k in store.records if k[0] == "job"]) == 1
    assert await JobService(store, dispatch).run_once()
    assert calls == [("page_agent", {"sessionId": "due"})]
    assert not await JobService(store, dispatch).run_once()


@pytest.mark.asyncio
async def test_proactive_pacing_uses_provider_headers_without_another_provider_call():
    calls = []
    def provider(request):
        calls.append(request)
        return httpx.Response(200, headers={"x-ratelimit-remaining-tokens": "10", "x-ratelimit-reset-tokens": "1m2s"},
            json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
                  "usage": {"prompt_tokens": 11, "completion_tokens": 3}})
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(provider))
    await ai.check()
    # A validated cache hit needs no provider capacity.
    assert (await ai.check())["metadata"]["cacheHit"] is True
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
    with pytest.raises(AiRateLimitError) as error:
        await ai.generate("another", {"different": "request"}, schema, model=ai.models["parse"], output_limit=100)
    assert 55 < error.value.retry_after_seconds <= 63
    assert len(calls) == 1
    assert (await ai.status())["dailyChargedTokens"] == 14
