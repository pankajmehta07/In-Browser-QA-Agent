import pytest

from backend.agent_contracts import AgentOptions, ExplorationLimit
from backend.agent_frontier import frontier
from backend.tests.support_agent_exploration import Harness, Site, pick, scripted


def test_frontier_keeps_same_url_spa_controls_and_option_values():
    controls = [dict(id='tab1', name='First', role='tab', type='button', href=''),
                dict(id='tab2', name='Second', role='tab', type='button', href=''),
                dict(id='select', name='Filter', role='combobox', tag='select', options=[
                    dict(label='One', value='1', ref='@1'), dict(label='Two', value='2', ref='@2')])]
    graph = {'states': [dict(id='s', url='https://example.test/', path=[], controls=controls)],
        'edges': [], 'skipped': [], 'attempts': [dict(stateId='s', controlRef='select', action='select', value='@1')]}
    offered = frontier(graph, 'other', 'https://example.test/', 3)
    assert {c['id'] for c in offered[0]['controls']} == {'tab1', 'tab2', 'select'}
    select = next(c for c in offered[0]['controls'] if c['id'] == 'select')
    assert select['untriedOptions'] == ['@2']


def test_equivalent_snapshot_attempts_deduplicate_without_overwriting_evidence():
    from backend.agent_frontier import attempted
    base = dict(selector='#filter', name='Filter', role='combobox', type='', options=[dict(value='blue', ref='@old')])
    graph = dict(states=[dict(id='old', structuralKey='structure', controls=[dict(base, id='c1')]),
        dict(id='new', structuralKey='structure', controls=[dict(base, id='c2', options=[dict(value='blue', ref='@new')])])],
        edges=[], attempts=[dict(stateId='old', controlRef='c1', action='select', value='@old')])
    assert attempted(graph, dict(stateId='new', controlRef='c2', action='select', value='@new'))
    assert not attempted(graph, dict(stateId='new', controlRef='c2', action='select', value='different'))


def test_frontier_bounds_preserve_distinct_query_and_hash_destinations():
    states = [dict(id=f's{index}', path=[], url='https://example.test/', controls=[
        dict(id=f'{index}-{i}', name=f'Page {i}', tag='a', role='link', href=f'https://example.test/?page={i}#tab{index}')
        for i in range(10)]) for index in range(5)]
    result = frontier(dict(states=states, edges=[], skipped=[]), 'current', 'https://example.test/', 3)
    assert len(result) == 3 and all(len(s['controls']) == 8 for s in result)
    assert all('click' in c['actions'] for s in result for c in s['controls'])


@pytest.mark.asyncio
async def test_snapshot_revisions_preserve_first_path_and_immutable_records():
    h = Harness()
    session = await h.start()
    observation = dict(id='one', structuralKey='same-structure', url='https://example.test/', controls=[], observationVersion=3)
    first = await h.agent.persist_state(session, observation, [{'canonical': True}])
    second = await h.agent.persist_state(session, {**observation, 'id': 'two'}, [{'detour': True}])
    assert first['path'] == second['path'] == [{'canonical': True}]
    assert (await h.store.get_record('agent_observation', session['id'] + ':one'))['id'] == 'one'
    assert len(session['graph']['states']) == 2


@pytest.mark.asyncio
async def test_stale_attempt_consumes_action_allowance(monkeypatch):
    from backend import agent_v2
    monkeypatch.setenv('AGENT_EVALUATION_NO_CACHE', '1')
    monkeypatch.setattr(agent_v2, 'estimate_request_tokens', lambda *args: 100)
    site = Site.standard()
    def vanish(payload):
        result = pick(payload, 'Projects')
        site.pages['home']['controls'] = []
        return result
    h = Harness(site=site, explorer=scripted(vanish))
    session = await h.run(maxActions=1)
    assert session['actionCount'] == 1
    assert len(session['graph']['attempts']) == 1
    assert 'action_limit' in [s['reason'] for s in session['graph']['skipped']]


@pytest.mark.asyncio
async def test_rejected_daily_reservation_does_not_charge_explorer():
    from backend.agent_state import AgentState
    from backend.tests.support_agent_exploration import MemoryStore
    store = MemoryStore()
    session = {'id': 'budget-test', '_budgetRole': 'explore', 'usage': [], 'options': AgentOptions().model_dump()}
    with pytest.raises(ValueError, match='daily'):
        await AgentState(store).reserve(session, 100, 1)
    assert await store.get_record('agent_role_tokens', 'budget-test:explore') is None


@pytest.mark.asyncio
async def test_malformed_correction_checkpoint_survives_provider_pause(monkeypatch):
    from backend import agent_v2
    from backend.ai_service import AiRateLimitError
    from backend.tests.support_agent_exploration import decide
    monkeypatch.setenv('AGENT_EVALUATION_NO_CACHE', '1')
    monkeypatch.setattr(agent_v2, 'estimate_request_tokens', lambda *args: 100)
    count = 0
    def policy(payload, schema, ai):
        nonlocal count
        count += 1
        if count == 1: return decide('interact', '', '')
        if count == 2: raise AiRateLimitError(10, 'rate')
        assert payload['correction']['problem']
        return decide('finish')
    h = Harness(explorer=policy)
    stopped = await h.run()
    assert stopped['status'] == 'waiting_for_provider'
    assert stopped['corrections'] == 1 and stopped['explorerCorrection']
    stopped['retryAt'] = 0
    await h.store.put_record('page_agent', stopped['id'], stopped)
    done = await h.advance()
    assert done['status'] == 'completed' and done['corrections'] == 1
    assert not done.get('explorerCorrection') and not h.acts()


@pytest.mark.asyncio
async def test_exact_compacted_payload_defines_reference_enums(monkeypatch):
    from backend import agent_v2
    from backend.tests.support_agent_exploration import decide
    monkeypatch.setenv('AGENT_EVALUATION_NO_CACHE', '1')
    monkeypatch.setattr(agent_v2, 'estimate_request_tokens', lambda *args: 100)
    h = Harness(explorer=lambda payload, schema, ai: decide('finish'))
    start = await h.start()
    owner = await h.agent.state.claim(start['id'])
    token = agent_v2._owner.set(owner)
    try:
        controls = [dict(id=f'c{i}', name='x' * 190, role='button', constraints={'pattern': 'y' * 90}) for i in range(200)]
        await h.agent.call(start, 'explore', {'currentState': 's', 'observations': [dict(id='s', controls=controls)],
            'frontier': [dict(stateId='f', controls=controls)]}, agent_v2.Decision)
        sent = h.ai.explore_calls()[0]
        assert sent['bytes'] <= 18000
        exact = {c['id'] for s in sent['payload']['observations'] + sent['payload']['frontier'] for c in s['controls']}
        assert set(sent['schema']['properties']['controlRef']['enum']) == exact | {''}
        assert start['contextDiagnostics'][-1]['omittedControls'] > 0
    finally:
        agent_v2._owner.reset(token)
        await h.agent.state.renew(start['id'], owner, release=True)
