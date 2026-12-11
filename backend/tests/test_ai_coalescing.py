import asyncio
import pytest
from backend.ai_service import AiService


def test_budgeted_generation_boundary_is_available():
    assert hasattr(AiService, '_generate_reserved')


class GateAi(AiService):
    def __init__(self):
        super().__init__(None, api_key='test')
        self.calls = 0
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.failure = None

    async def _generate_reserved(self, task, payload, schema, **kwargs):
        self.calls += 1
        self.entered.set()
        await self.release.wait()
        if self.failure:
            raise self.failure
        value = {'ok': True}
        if kwargs.get('validate'):
            value = kwargs['validate'](value)
        return {'value': value, 'metadata': {'cacheHit': False, 'inputTokens': 20, 'outputTokens': 1}}


@pytest.mark.asyncio
async def test_coalescing_validates_each_caller_and_returns_independent_values(monkeypatch):
    monkeypatch.delenv('AGENT_EVALUATION_NO_CACHE', raising=False)
    ai = GateAi()
    checks = []
    def validate(value):
        checks.append(value.copy())
        return value
    first = asyncio.create_task(ai.generate('workflow', {}, {'type': 'object'}, validate=validate))
    await ai.entered.wait()
    second = asyncio.create_task(ai.generate('workflow', {}, {'type': 'object'}, validate=validate))
    await asyncio.sleep(0)
    ai.release.set()
    one, two = await asyncio.gather(first, second)
    assert ai.calls == 1 and len(checks) == 2
    assert two['metadata']['coalesced'] and two['metadata']['inputTokens'] == 0
    one['value']['ok'] = False
    assert two['value']['ok'] is True


@pytest.mark.asyncio
async def test_follower_cancellation_does_not_cancel_owner():
    ai = GateAi()
    first = asyncio.create_task(ai.generate('workflow', {}, {}))
    await ai.entered.wait()
    second = asyncio.create_task(ai.generate('workflow', {}, {}))
    await asyncio.sleep(0)
    second.cancel()
    with pytest.raises(asyncio.CancelledError):
        await second
    ai.release.set()
    assert (await first)['value']['ok']
    assert ai.calls == 1


@pytest.mark.asyncio
async def test_different_session_budgets_are_never_coalesced():
    ai = GateAi()
    tasks = [asyncio.create_task(ai.generate('workflow', {}, {}, budget_session={'id': identity})) for identity in ('a', 'b')]
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    ai.release.set()
    await asyncio.gather(*tasks)
    assert ai.calls == 2


@pytest.mark.asyncio
async def test_failed_shared_request_does_not_start_a_second_provider_call():
    ai = GateAi()
    ai.failure = ValueError('provider unavailable')
    first = asyncio.create_task(ai.generate('workflow', {}, {}))
    await ai.entered.wait()
    second = asyncio.create_task(ai.generate('workflow', {}, {}))
    await asyncio.sleep(0)
    ai.release.set()
    results = await asyncio.gather(first, second, return_exceptions=True)
    assert all(isinstance(value, ValueError) for value in results)
    assert ai.calls == 1


@pytest.mark.asyncio
async def test_identical_calls_share_one_real_budget_reservation(monkeypatch):
    import httpx
    from datetime import datetime, timezone
    from backend.tests.test_page_agent import MemoryStore
    monkeypatch.setenv('LLM_DAILY_TOKEN_BUDGET', '1000')
    calls = []
    async def provider(request):
        calls.append(request)
        await asyncio.sleep(.03)
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': '{"ok":true}'}}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 10}})
    ai = AiService(MemoryStore(), api_key='test', transport=httpx.MockTransport(provider))
    schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok'], 'additionalProperties': False}
    results = await asyncio.gather(*(ai.generate('connection', {'request': 'ok'}, schema, output_limit=100) for _ in range(5)))
    assert len(calls) == 1
    assert all(result['value'] == {'ok': True} for result in results)
    ledger = await ai.store.get_record('agent_budget', datetime.now(timezone.utc).date().isoformat())
    assert ledger['charged'] == 20 and ledger['pending'] == 0


@pytest.mark.asyncio
async def test_owner_cancellation_keeps_uncertain_provider_usage_charged(monkeypatch):
    import httpx
    from datetime import datetime, timezone
    from backend.tests.test_page_agent import MemoryStore
    monkeypatch.setenv('LLM_DAILY_TOKEN_BUDGET', '1000')
    entered = asyncio.Event()
    async def provider(request):
        entered.set()
        await asyncio.Event().wait()
    ai = AiService(MemoryStore(), api_key='test', transport=httpx.MockTransport(provider))
    owner = asyncio.create_task(ai.generate('connection', {}, {'type': 'object'}, output_limit=100))
    await asyncio.wait_for(entered.wait(), 1)
    owner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await owner
    ledger = await ai.store.get_record('agent_budget', datetime.now(timezone.utc).date().isoformat())
    assert ledger['charged'] == ledger['uncertain'] > 0
    assert ledger['pending'] == 0
