import copy
from backend.tests.test_agent_grounding import graph, draft
from backend.tests.test_page_agent import MemoryStore
import pytest


class PipelineAi:
    api_key = "fake"
    models = {"workflow": "planner", "parse": "explorer"}
    def __init__(self, bad_review=False):
        self.calls, self.bad_review = [], bad_review
    async def generate(self, task, payload, schema, **kwargs):
        self.calls.append((task, copy.deepcopy(payload)))
        if task == "agent_explore":
            value = {"action": "finish", "stateId": "s1", "controlRef": "", "value": "", "question": "", "reason": "Sufficient evidence"}
        elif task == "agent_critic":
            value = {"verdicts": [{"caseIndex": 0, "decision": "revise" if self.bad_review else "accept", "reasons": ["Review this assertion"] if self.bad_review else [], "evidence": ["s1"]}]}
        else:
            value = {"cases": [draft()], "questions": []}
        return {"value": value, "metadata": {"model": kwargs.get("model"), "inputTokens": 20, "outputTokens": 20}}


class FakeBrowser:
    blocked = []
    def __init__(self, *_args, **_kwargs): pass
    async def __aenter__(self): return self
    async def __aexit__(self, *_): pass
    async def observe(self): return {**graph()["states"][0], "navigationUrl": "https://staging.example/", "title": "Unseen form"}
    async def visit(self, *_): pass
    async def act(self, *_): raise AssertionError("No actions expected in finish fixture")


@pytest.mark.asyncio
async def test_llm_pipeline_uses_explorer_planner_critic_and_preserves_evidence():
    from backend.agent_v2 import GeneralizedAgent
    ai, store = PipelineAi(), MemoryStore()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Validate title", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"])
    assert result["status"] == "completed"
    assert [task for task, _ in ai.calls] == ["agent_explore", "agent_plan", "agent_critic"]
    assert result["cases"][0]["status"] == "ready"
    assert result["cases"][0]["evidence"] == ["s1"]
    assert result["cases"][0]["critic"]["decision"] == "accept"
    assert result["usage"] and "rawName" not in str(ai.calls)
    decisions = await store.list_records('agent_decision', 100)
    assert {item['role'] for item in decisions} == {'explore', 'plan', 'critic'}


@pytest.mark.asyncio
async def test_critic_has_at_most_one_repair_and_cannot_auto_accept_disagreement():
    from backend.agent_v2 import GeneralizedAgent
    ai, store = PipelineAi(True), MemoryStore()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Validate title", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"])
    assert [task for task, _ in ai.calls].count("agent_plan") == 2
    assert len([item for item in result["usage"] if item["role"] == "critic"]) == 2
    assert [task for task, _ in ai.calls].count("agent_critic") <= 2  # identical repaired evidence can reuse a validated verdict
    assert result["cases"][0]["status"] == "needs_review"


@pytest.mark.asyncio
async def test_unavailable_model_pauses_without_rule_fallback():
    from backend.agent_v2 import GeneralizedAgent
    ai, store = PipelineAi(), MemoryStore(); ai.api_key = ""
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Validate", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"])
    assert result["status"] == "failed" and "provider" in result["error"].lower()
    assert not ai.calls and not result["cases"]


@pytest.mark.asyncio
async def test_publish_requires_review_and_pins_graph_instead_of_live_conversation():
    from backend.agent_v2 import GeneralizedAgent
    ai, store = PipelineAi(), MemoryStore()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Validate title", True, False, {"exploration": "model"})
    result = await agent.advance(session["id"]); case = result["cases"][0]
    with pytest.raises(ValueError, match="review"):
        await agent.publish(session["id"], case["id"], {})
    saved = await agent.publish(session["id"], case["id"], {"reviewed": True})
    assert saved["plan"]["agentVersion"] == 2
    assert saved['plan']['targetUrl'] == session['targetUrl']
    result["graph"]["states"].clear()
    assert saved["plan"]["graph"]["states"]


@pytest.mark.asyncio
async def test_duplicate_answers_are_rejected_and_requirements_are_explicit():
    from backend.agent_v2 import GeneralizedAgent
    agent, store = None, MemoryStore()
    agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Validate title", True, False, {"exploration": "model"})
    agent.question(session, "What happens after valid submission?")
    await store.put_record("page_agent", session["id"], session)
    pending = session["pending"]["id"]
    answered = await agent.respond(session["id"], pending, "Show a confirmation")
    assert answered["requirements"][0]["confirmed"] is True
    with pytest.raises(ValueError, match="current"):
        await agent.respond(session["id"], pending, "Answer twice")


@pytest.mark.asyncio
async def test_login_answers_store_secret_references_not_plaintext_in_session():
    from backend.agent_v2 import GeneralizedAgent
    class SecretStore(MemoryStore):
        async def put_secret(self, key, value): self.secret = (key, value)
    store = SecretStore()
    agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create("https://staging.example/", "Test sign in", True, False, {"exploration": "model"})
    agent.question(session, "Provide staging credentials", "login_test_data")
    await store.put_record("page_agent", session['id'], session)
    result = await agent.respond(session['id'], session['pending']['id'], {
        'username': 'qa@example.test', 'password': 'private-demo-value', 'successTarget': 'Dashboard',
        'errorTarget': 'Invalid credentials', 'negativeAuthorized': True})
    assert store.secret[1]['login_password'] == 'private-demo-value'
    assert 'private-demo-value' not in str(result)
    assert 'qa@example.test' not in str(result)
    assert result['credentialRef'] == store.secret[0]
    assert result['requirements'][0]['confirmed']


@pytest.mark.asyncio
async def test_unknown_credential_reference_cannot_be_published():
    from backend.agent_v2 import GeneralizedAgent
    store = MemoryStore(); agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create('https://staging.example/', 'Test field', True, False, {"exploration": "model"})
    result = await agent.advance(session['id']); case = result['cases'][0]
    case['draft']['credentialRef'] = 'some-other-session'
    await store.put_record('page_agent', session['id'], result)
    with pytest.raises(ValueError, match='credential reference'):
        await agent.publish(session['id'], case['id'], {'reviewed': True})


@pytest.mark.asyncio
async def test_uncertain_restart_never_replays_an_interaction():
    from backend.agent_v2 import GeneralizedAgent
    store, ai = MemoryStore(), PipelineAi()
    agent = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
    session = await agent.create('https://staging.example/', 'Test form', True, False, {"exploration": "model"})
    session['inFlightAction'] = {'decision': {'action': 'interact'}}
    await store.put_record('page_agent', session['id'], session)
    result = await agent.advance(session['id'])
    assert result['status'] == 'waiting_for_user'
    assert result['pending']['purpose'] == 'uncertain'
    assert not ai.calls


@pytest.mark.asyncio
async def test_timeout_is_cumulative_across_exploration_resumes(monkeypatch):
    from backend.agent_v2 import GeneralizedAgent
    import asyncio
    store = MemoryStore(); agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create('https://staging.example/', 'Test form', True, False, {"exploration": "model"})
    session['explorationElapsed'] = 300
    async def forbidden(*args): raise AssertionError('No new browser work after cumulative deadline')
    monkeypatch.setattr(agent, '_explore', forbidden, raising=False)
    await agent.explore(session)
    assert session['stage'] == 'design'
    assert any(item['reason'] == 'time_limit' for item in session['graph']['skipped'])


@pytest.mark.asyncio
@pytest.mark.parametrize('tag', ['button', 'a'])
async def test_restoring_path_requires_fresh_exact_action_approval(tag):
    from backend.agent_v2 import GeneralizedAgent
    store = MemoryStore(); agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create('https://staging.example/', 'Test workflow', True, False, {"exploration": "model"})
    session['graph'] = graph()
    control = session['graph']['states'][0]['controls'][0]
    control.update(tag=tag, name='Open Apollo', record='Apollo')
    path = [{'stateId': 's1', 'controlRef': 'owner', 'action': 'click', 'value': 'reviewed-value'}]
    assert await agent.restore(session, FakeBrowser(), path) is False
    question = session['pending']['text']
    assert 'click' in question and 'Apollo' in question and 'reviewed-value' in question


@pytest.mark.asyncio
async def test_publication_rejects_hidden_existing_record_actions_in_restoration():
    from backend.agent_v2 import GeneralizedAgent
    store = MemoryStore(); agent = GeneralizedAgent(store, PipelineAi(), browser_factory=FakeBrowser)
    session = await agent.create('https://staging.example/', 'Test form', True, False, {"exploration": "model"})
    result = await agent.advance(session['id'])
    state = result['graph']['states'][0]
    state['controls'][0]['record'] = 'Existing Apollo'
    state['path'] = [{'stateId': 's1', 'controlRef': 'owner', 'action': 'click', 'value': ''}]
    await store.put_record('page_agent', session['id'], result)
    with pytest.raises(ValueError, match='restoration'):
        await agent.publish(session['id'], result['cases'][0]['id'], {'reviewed': True})


@pytest.mark.asyncio
async def test_model_schemas_constrain_references_to_supplied_observations():
    from backend.agent_v2 import GeneralizedAgent
    class SchemaAi(PipelineAi):
        async def generate(self, task, payload, schema, **kwargs):
            if task == 'agent_explore':
                assert set(schema['properties']['stateId']['enum']) == {'s1', ''}
                assert set(schema['properties']['controlRef']['enum']) == {'owner', 'title', ''}
            if task == 'agent_plan':
                assert set(schema['$defs']['Step']['properties']['controlRef']['enum']) == {'owner', 'title'}
            return await super().generate(task, payload, schema, **kwargs)
    agent = GeneralizedAgent(MemoryStore(), SchemaAi(), browser_factory=FakeBrowser)
    session = await agent.create('https://staging.example/', 'Test form', True, False, {"exploration": "model"})
    result = await agent.advance(session['id'])
    assert result['status'] == 'completed', result.get('error')
