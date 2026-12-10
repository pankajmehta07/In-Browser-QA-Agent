import copy
import json

import httpx
import pytest

from backend.ai_service import AiService, AiRateLimitError
from backend.agent_state import AgentState
from backend.tests.test_page_agent import MemoryStore
from backend.tests.test_agent_pipeline import PipelineAi, FakeBrowser


SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}},
          "required": ["ok"], "additionalProperties": False}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 401, 413, 429])
async def test_confirmed_rejections_release_reservation(status):
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(
        lambda _: httpx.Response(status, headers={"retry-after": "0"})))
    with pytest.raises(ValueError):
        await ai.check()
    usage = await ai.status()
    assert usage["dailyChargedTokens"] == 0
    assert usage["dailyPendingTokens"] == 0


@pytest.mark.asyncio
async def test_ambiguous_transport_failure_stays_charged_but_is_not_actual_usage():
    def provider(request):
        raise httpx.ReadTimeout("uncertain", request=request)
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(provider))
    with pytest.raises(httpx.ReadTimeout):
        await ai.check()
    usage = await ai.status()
    assert usage["dailyChargedTokens"] > 0
    assert usage["dailyUncertainTokens"] == usage["dailyChargedTokens"]
    assert usage["dailyPendingTokens"] == 0
    assert usage["dailyActualTokens"] == 0


@pytest.mark.asyncio
async def test_provider_usage_is_charged_even_if_response_is_incomplete():
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(lambda _: httpx.Response(200,
        json={"choices": [{"finish_reason": "length"}], "usage": {"prompt_tokens": 11, "completion_tokens": 3}})))
    with pytest.raises(ValueError, match="incomplete"):
        await ai.check()
    assert (await ai.status())["dailyChargedTokens"] == 14
    assert (await ai.status())["dailyActualTokens"] == 14


@pytest.mark.asyncio
async def test_budget_settlement_is_idempotent_and_reports_limit_scope():
    state = AgentState(MemoryStore())
    session = {"id": "one", "options": {"tokenBudget": 1000}}
    reservation = await state.reserve(session, 800, 1000)
    await state.settle(reservation, 20)
    await state.settle(reservation, 20)
    assert (await state.store.get_record("agent_tokens", "one"))["charged"] == 20
    with pytest.raises(ValueError, match="session"):
        await state.reserve({**session, "options": {"tokenBudget": 21}}, 2, 1000)


@pytest.mark.asyncio
async def test_english_request_estimate_does_not_charge_one_token_per_byte():
    from backend.ai_service import estimate_request_tokens
    payload = {"text": "Observed project name and required fields. " * 100}
    amount = estimate_request_tokens(payload, SCHEMA, 100)
    assert 100 < amount < len(json.dumps(payload)) * .7
    assert estimate_request_tokens({"text": "\u0928\u0947\u092a\u093e\u0932" * 100}, SCHEMA, 100) > 500


@pytest.mark.asyncio
async def test_agent_waits_and_retries_only_rejected_model_request(monkeypatch):
    from backend.agent_v2 import GeneralizedAgent
    class LimitedAi(PipelineAi):
        attempts = 0
        async def generate(self, task, payload, schema, **kwargs):
            if task == "agent_plan":
                self.attempts += 1
                if self.attempts == 1:
                    raise AiRateLimitError(0)
            return await super().generate(task, payload, schema, **kwargs)
    ai, store = LimitedAi(), MemoryStore()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"])
    assert result["status"] == "completed"
    assert ai.attempts == 2
    assert [task for task, _ in ai.calls].count("agent_explore") == 1
    assert any(event["kind"] == "rate_limit" for event in result["events"])


@pytest.mark.asyncio
async def test_agent_rate_limit_retries_are_bounded():
    from backend.agent_v2 import GeneralizedAgent
    class LimitedAi(PipelineAi):
        attempts = 0
        async def generate(self, *args, **kwargs):
            self.attempts += 1
            raise AiRateLimitError(0)
    ai, store = LimitedAi(), MemoryStore()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"])
    assert result["status"] == "failed"
    assert ai.attempts == 3
    assert not result.get("inFlightAction")


def test_compact_observations_preserve_options_and_contracts():
    from backend.agent_v2 import GeneralizedAgent
    from backend.tests.test_agent_grounding import graph
    session = {"graph": graph()}
    before = copy.deepcopy(session)
    evidence = GeneralizedAgent.evidence(session)
    assert session == before
    owner = next(c for c in evidence[0]["controls"] if c["id"] == "owner")
    assert owner["options"]
    assert "record" not in owner  # empty optional metadata adds no evidence
    assert "tag" not in owner or owner["tag"] is not None


@pytest.mark.asyncio
async def test_rate_limit_cooldown_is_shared_and_does_not_reserve_more_budget():
    calls = []
    def provider(request):
        calls.append(request)
        return httpx.Response(429, headers={"retry-after": "10"})
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(provider))
    for _ in range(2):
        with pytest.raises(AiRateLimitError):
            await ai.check()
    assert len(calls) == 1
    assert (await ai.status())["dailyChargedTokens"] == 0


@pytest.mark.asyncio
async def test_cached_result_reports_zero_new_tokens():
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(lambda _: httpx.Response(200,
        json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
              "usage": {"prompt_tokens": 11, "completion_tokens": 3}})))
    await ai.check()
    cached = await ai.check()
    assert cached["metadata"]["cacheHit"] is True
    assert cached["metadata"]["inputTokens"] == cached["metadata"]["outputTokens"] == 0
    assert (await ai.status())["dailyChargedTokens"] == 14


@pytest.mark.asyncio
async def test_retry_cannot_repeat_completed_critic_revision():
    from backend.agent_v2 import GeneralizedAgent
    class InterruptedAi(PipelineAi):
        critics = 0
        async def generate(self, task, payload, schema, **kwargs):
            if task == "agent_critic":
                self.critics += 1
                if self.critics == 2:
                    raise AiRateLimitError(100)
            return await super().generate(task, payload, schema, **kwargs)
    ai, store = InterruptedAi(True), MemoryStore()
    # Changed batches avoid a deliberate cache hit on identical repaired cases.
    original_generate = ai.generate
    async def generate(task, payload, schema, **kwargs):
        result = await original_generate(task, payload, schema, **kwargs)
        if task == "agent_plan":
            result["value"]["cases"][0]["name"] = f"Case {len(ai.calls)}"
        return result
    ai.generate = generate
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
    stopped = await agent.advance(session["id"])
    assert stopped["status"] == "waiting_for_provider"
    stopped["retryAt"] = 0
    await store.put_record("page_agent", session["id"], stopped)
    result = await agent.advance(session["id"])
    assert result["status"] == "completed"
    assert [task for task, _ in ai.calls].count("agent_plan") == 2
    assert result["cases"][0]["status"] == "needs_review"


@pytest.mark.asyncio
async def test_explorer_sends_current_controls_not_entire_history():
    from backend.agent_v2 import GeneralizedAgent
    class HistoryAi(PipelineAi):
        async def generate(self, task, payload, schema, **kwargs):
            if task == "agent_explore":
                assert [s["id"] for s in payload["observations"]] == ["s1"]
                assert {s["id"] for s in payload["knownStates"]} == {"s1", "previous"}
            return await super().generate(task, payload, schema, **kwargs)
    ai, store = HistoryAi(), MemoryStore()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
    from backend.tests.test_agent_grounding import graph
    previous = copy.deepcopy(graph()["states"][0]); previous["id"] = "previous"
    session["graph"]["states"].append(previous)
    await store.put_record("page_agent", session["id"], session)
    result = await agent.advance(session["id"])
    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_daily_provider_quota_is_not_treated_as_short_retry():
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(lambda _: httpx.Response(429,
        headers={"retry-after": "2"}, json={"error": {"message": "Rate limit reached on tokens per day (TPD)"}})))
    with pytest.raises(AiRateLimitError, match="daily") as failure:
        await ai.check()
    assert failure.value.limit_kind == "daily"
    assert (await ai.status())["dailyChargedTokens"] == 0


@pytest.mark.asyncio
async def test_failed_generation_without_usage_is_estimate_not_actual_usage():
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(lambda _: httpx.Response(400,
        json={"error": {"failed_generation": '{"ok":true}', "message": "Schema failure"}})))
    with pytest.raises(ValueError):
        await ai.check()
    status = await ai.status()
    assert status["dailyUncertainTokens"] > 0
    assert status["dailyActualTokens"] == 0
