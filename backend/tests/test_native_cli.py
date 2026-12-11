import asyncio
import json
from types import SimpleNamespace
import pytest
from backend.tests.test_page_agent import MemoryStore, FakeAi


@pytest.mark.asyncio
async def test_cli_mode_requires_explicit_scope_and_keeps_native_action_ceiling(monkeypatch):
    from backend.native_cli import NativeCliAgent
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
    agent = NativeCliAgent(MemoryStore(), FakeAi())
    with pytest.raises(ValueError, match='authoriz'):
        await agent.create('http://127.0.0.1:5173/', 'Test login', False, False, None)
    row = await agent.create('http://127.0.0.1:5173/', 'Test login', True, False, {'maxActions': 60})
    assert row['agentVersion'] == 4 and row['options']['maxActions'] == 30
    assert not row['cases']


@pytest.mark.asyncio
async def test_cli_approval_is_digest_bound_and_never_exposes_private_input(monkeypatch):
    from backend.native_cli import NativeCliAgent, CliInteraction
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
    store = MemoryStore(); agent = NativeCliAgent(store, FakeAi())
    row = await agent.create('http://127.0.0.1:5173/', 'Test login', True, False, None)
    hook = CliInteraction(agent, row)
    steps = [SimpleNamespace(action='type', target='Password', value='secret-value', scope=None)]
    review = SimpleNamespace(status='approved', reason='Observed field', issues=[], suggested_plan=None)
    waiting = asyncio.create_task(hook.review(steps, review))
    for _ in range(20):
        await asyncio.sleep(0)
        if row.get('pending'): break
    pending = row['pending']
    assert 'secret-value' not in json.dumps(await store.get_record('page_agent', row['id']))
    with pytest.raises(ValueError, match='changed'):
        await agent.respond(row['id'], pending['id'], {'decision': 'approve', 'planDigest': 'stale'})
    assert not waiting.done()
    await agent.respond(row['id'], pending['id'], {'decision': 'approve', 'planDigest': pending['planDigest']})
    assert (await waiting)[0] == 'approve'
    await hook.before_action(steps[0])
    assert row['actionCount'] == 1 and row['pendingAction']
    with pytest.raises(ValueError, match='uncertain'):
        await hook.after_action({'result': {'action': 'type', 'target': 'Password', 'value': 'secret-value', 'status': 'failed'}})
    assert row['pendingAction']


@pytest.mark.asyncio
async def test_native_calls_share_prototype_daily_and_session_reservations():
    from backend.native_cli import CliBudgetStore
    store = MemoryStore(); row = {'id': 'cli-one', 'options': {'tokenBudget': 1000}}
    ledger = CliBudgetStore(store, row)
    one = await ledger.reserve('ignored', 'cli_judge', 'existing-model', 700, 1000)
    with pytest.raises(ValueError, match='budget'):
        await ledger.reserve('ignored', 'cli_proposer', 'existing-model', 700, 1000)
    await ledger.settle(one, status='succeeded', input_tokens=100, output_tokens=20, charged_tokens=120, estimated=False)
    assert (await store.get_record('agent_tokens', 'cli-one'))['charged'] == 120


@pytest.mark.asyncio
async def test_page_agent_routes_cli_without_legacy_validation_and_refuses_replay(monkeypatch):
    from backend.page_agent import PageAgentService
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
    service = PageAgentService(MemoryStore(), FakeAi())
    row = await service.create('http://127.0.0.1:5173/', 'Inspect login', authorized=True, agent_mode='native_cli')
    assert (await service.get(row['id']))['agentVersion'] == 4
    with pytest.raises(ValueError, match='replay'):
        await service.retry(row['id'])
    assert (await service.cancel(row['id']))['status'] == 'cancelled'
    assert (await service.delete(row['id']))['deleted'] is True
    await service.shutdown()


@pytest.mark.asyncio
async def test_cli_rejection_override_duplicate_approval_and_stopped_plan(monkeypatch):
    from backend.native_cli import NativeCliAgent, CliInteraction
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
    agent = NativeCliAgent(MemoryStore(), FakeAi())
    row = await agent.create('http://127.0.0.1:5173/', 'Inspect login', True, False, None)
    hook = CliInteraction(agent, row)
    waiting = asyncio.create_task(hook.review([SimpleNamespace(action='click', target='Login', value=None)],
        SimpleNamespace(status='rejected', reason='Unknown prerequisite', issues=[])))
    await asyncio.sleep(0)
    pending = row['pending']; answer = {'decision': 'approve', 'planDigest': pending['planDigest']}
    with pytest.raises(ValueError, match='acknowledge'):
        await agent.respond(row['id'], pending['id'], answer)
    await agent.respond(row['id'], pending['id'], {**answer, 'decision': 'stop'})
    with pytest.raises(ValueError, match='changed'):
        await agent.respond(row['id'], pending['id'], answer)
    assert (await waiting)[0] == 'stop'
    with pytest.raises(ValueError, match='approved'):
        await hook.before_action(SimpleNamespace(action='click', target='Login', value=None))
    assert row['actionCount'] == 0


@pytest.mark.asyncio
async def test_cli_restart_preserves_uncertain_action_and_never_restarts(monkeypatch):
    from backend.native_cli import NativeCliAgent
    monkeypatch.setenv('AGENT_ALLOWED_ORIGINS', 'http://127.0.0.1:5173')
    store = MemoryStore(); agent = NativeCliAgent(store, FakeAi())
    row = await agent.create('http://127.0.0.1:5173/', 'Inspect login', True, False, None)
    row.update(status='running', pendingAction={'action': 'click', 'target': 'Submit'})
    restored = await agent.get(row['id'])
    assert restored['status'] == 'interrupted' and restored['pendingAction']
    assert (await agent.advance(row['id']))['status'] == 'interrupted'
    assert not agent.tasks
