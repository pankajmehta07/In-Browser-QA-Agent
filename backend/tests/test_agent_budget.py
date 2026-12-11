import asyncio
import pytest
from backend.tests.test_page_agent import MemoryStore
from backend.agent_state import AgentState


@pytest.mark.asyncio
async def test_concurrent_reservations_cannot_overspend_session_or_daily_limit():
    state = AgentState(MemoryStore())
    session = {"id": "one", "options": {"tokenBudget": 1000}}
    results = await asyncio.gather(*(state.reserve(session, 600, 1000) for _ in range(8)), return_exceptions=True)
    assert len([r for r in results if isinstance(r, dict)]) == 1
    assert len([r for r in results if isinstance(r, ValueError)]) == 7


@pytest.mark.asyncio
async def test_expired_lease_owner_cannot_write_and_other_sessions_are_independent():
    store = MemoryStore(); state = AgentState(store)
    for identity in ["a", "b"]: await store.put_record("page_agent", identity, {"id": identity, "status": "queued"})
    owner = await state.claim("a")
    assert await state.claim("a") is None
    assert await state.claim("b")
    await state.renew("a", owner, release=True)
    with pytest.raises(asyncio.CancelledError): await state.save({"id": "a", "status": "running"}, owner)


@pytest.mark.asyncio
async def test_model_capability_check_refuses_unverified_structured_model():
    from backend.ai_service import AiService
    service = AiService(MemoryStore(), api_key="test")
    with pytest.raises(ValueError, match="structured"):
        await service.require_agent_capability("invented-provider/model")


@pytest.mark.asyncio
async def test_shared_ai_reserves_before_concurrent_provider_calls(monkeypatch):
    import httpx
    from backend.ai_service import AiService
    monkeypatch.setenv("LLM_DAILY_TOKEN_BUDGET", "1000")
    calls = []
    async def provider(request):
        calls.append(request)
        await asyncio.sleep(.03)
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"ok":true}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10}})
    ai = AiService(MemoryStore(), api_key="test", transport=httpx.MockTransport(provider))
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
    results = await asyncio.gather(*(ai.generate("connection", {"request": "ok", "requestId": index}, schema, output_limit=100) for index in range(5)), return_exceptions=True)
    assert len(calls) == 1
    assert len([r for r in results if isinstance(r, ValueError)]) == 4
