import asyncio
import os
import uuid
import pytest
from backend.storage import RecordStore
from backend.agent_state import AgentState
from backend.tests.test_agent_browser import controlled_site


@pytest.mark.asyncio
async def test_explorer_reservations_share_half_budget_atomically_and_do_not_leak_on_rejection():
    url = os.getenv('QA_TEST_DATABASE_URL')
    if not url: pytest.skip('Requires isolated QA_TEST_DATABASE_URL')
    store = RecordStore(url, 'explorer-budget-' + uuid.uuid4().hex)
    try:
        await store.initialize()
        session = dict(id='session', options=dict(tokenBudget=1000), usage=[], _budgetRole='explore')
        outcomes = await asyncio.gather(*(AgentState(store).reserve(session, 300, 10000) for _ in range(4)), return_exceptions=True)
        accepted = [r for r in outcomes if isinstance(r, dict)]
        assert len(accepted) == 1
        await AgentState(store).settle(accepted[0], 100)
        plan = await AgentState(store).reserve({**session, '_budgetRole': 'plan'}, 700, 10000)
        with pytest.raises(ValueError, match='session'):
            await AgentState(store).reserve(session, 400, 10000)
        assert (await store.get_record('agent_role_tokens', 'session:explore'))['charged'] == 100
        await AgentState(store).settle(plan, 50)
    finally:
        pool = await store._pool()
        await pool.execute('DELETE FROM records WHERE team_id=$1', store.team_id)
        await pool.execute('DELETE FROM teams WHERE id=$1', store.team_id)
        await store.close()


@pytest.mark.asyncio
async def test_draft_trial_persists_through_queue_without_creating_library_entry(controlled_site, monkeypatch):
    import copy
    from backend.agent_browser import BrowserObserver
    from backend.draft_execution import DraftExecutionService
    from backend.jobs import JobService
    from backend.job_dispatch import dispatch_job
    from backend.page_agent import PageAgentService
    from backend.tests.test_draft_execution import fixture
    from backend.tests.test_agent_pipeline import PipelineAi
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url: pytest.skip("Requires isolated QA_TEST_DATABASE_URL")
    monkeypatch.setenv("QA_HEADLESS", "true")
    team = "trial-" + uuid.uuid4().hex
    store = RecordStore(url, team)
    try:
        await store.initialize()
        _, session, review = await fixture(store)
        session["targetUrl"] = controlled_site[0]
        async with BrowserObserver(controlled_site[0]) as browser:
            state = await browser.observe()
        field = next(c for c in state["controls"] if c["name"] == "Frame value")
        step = {"stateId": state["id"], "controlRef": field["id"], "action": "clear", "value": ""}
        case = session["cases"][0]["draft"]
        case.update(evidence=[state["id"]], steps=[step], assertions=[{**step, "action": "check_invalid"}])
        session["graph"] = {"states": [state], "edges": [], "skipped": []}
        await store.put_record("page_agent", "session", session)
        review["reviewedDraft"] = copy.deepcopy(case)
        service = DraftExecutionService(store)
        snapshot = await service.prepare("session", "case", review)
        jobs = JobService(store, lambda kind, data: dispatch_job(kind, data, store))
        job = await jobs.enqueue("run", {"draftRunId": snapshot["id"]}, "trial-click-1")
        await service.link_job(snapshot, job)
        await store.close()
        store = RecordStore(url, team)
        jobs = JobService(store, lambda kind, data: dispatch_job(kind, data, store))
        assert await jobs.run_once()
        result = (await jobs.get(job["id"]))["result"]
        assert result["status"] == "passed" and result["experimental"] is True
        assert result["expectationConfirmed"] is False
        assert not await store.list_records("test", 10)
        assert await store.get_record("run", result["savedRunId"])
        restored = await PageAgentService(store, PipelineAi()).get("session")
        assert restored["cases"][0]["lastDraftRun"]["id"] == job["id"]
        assert restored["cases"][0]["status"] == "needs_review"
        assert not await jobs.run_once()
        assert controlled_site[1] == []
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_provider_wait_survives_postgres_service_restart_and_worker_resume():
    from backend.agent_v2 import GeneralizedAgent
    from backend.jobs import JobService
    from backend.tests.test_agent_pipeline import FakeBrowser
    from backend.tests.test_agent_waiting import LimitedAi
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url: pytest.skip("Requires isolated QA_TEST_DATABASE_URL")
    team = "wait-" + uuid.uuid4().hex
    store = RecordStore(url, team)
    try:
        await store.initialize()
        ai = LimitedAi("agent_critic")
        first = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
        session = await first.create("https://staging.example/", "Check title", True, False, {"exploration": "model"})
        waiting = await first.advance(session["id"])
        assert waiting["status"] == "waiting_for_provider"
        assert waiting["candidateBatch"]
        await store.close()
        store = RecordStore(url, team)
        waiting = await store.get_record("page_agent", session["id"])
        waiting["retryAt"] = 0
        await store.put_record("page_agent", session["id"], waiting)
        resumed = GeneralizedAgent(store, ai, browser_factory=FakeBrowser)
        async def dispatch(kind, data):
            assert kind == "page_agent"
            return await resumed.advance(data["sessionId"])
        jobs = JobService(store, dispatch)
        assert await jobs.run_once()
        done = await store.get_record("page_agent", session["id"])
        assert done["status"] == "completed"
        assert len(done["cases"]) == 1
        assert [task for task, _ in ai.calls].count("agent_plan") == 1
        assert not await jobs.run_once()
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_postgres_lease_fencing_and_atomic_budget_across_service_instances():
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url: pytest.skip("Requires isolated QA_TEST_DATABASE_URL")
    store = RecordStore(url, "v2-" + uuid.uuid4().hex)
    try:
        await store.initialize()
        await store.put_record("page_agent", "session", {"id": "session", "status": "queued", "options": {"tokenBudget": 1000}})
        one, two = AgentState(store), AgentState(store)
        claims = await asyncio.gather(one.claim("session"), two.claim("session"))
        assert len([owner for owner in claims if owner]) == 1
        owner = next(owner for owner in claims if owner)
        await one.renew("session", owner, release=True)
        with pytest.raises(asyncio.CancelledError): await two.save({"id": "session", "status": "completed"}, owner)
        reservations = await asyncio.gather(*(AgentState(store).reserve({"id": "session", "options": {"tokenBudget": 1000}}, 600, 1000) for _ in range(6)), return_exceptions=True)
        assert sum(isinstance(item, dict) for item in reservations) == 1
        reservation = next(item for item in reservations if isinstance(item, dict))
        await asyncio.gather(one.settle(reservation, 25), two.settle(reservation, 25))
        usage = await store.get_record("agent_tokens", "session")
        assert usage["charged"] == usage["actual"] == 25
        assert usage["pending"] == 0
        await store.delete_record("page_agent", "session")
        assert await one.claim("session") is None
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM records WHERE team_id=$1", store.team_id)
        await pool.execute("DELETE FROM teams WHERE id=$1", store.team_id)
        await store.close()


@pytest.mark.asyncio
async def test_grounded_plan_publishes_idempotently_and_runs_after_service_restart(controlled_site, monkeypatch):
    from backend.agent_v2 import GeneralizedAgent
    from backend.agent_runner import execute_grounded
    url = os.getenv('QA_TEST_DATABASE_URL')
    if not url: pytest.skip('Requires isolated QA_TEST_DATABASE_URL')
    monkeypatch.setenv('QA_HEADLESS', 'true')
    class Model:
        api_key = 'mock-only'
        models = {'parse': 'mock-explorer', 'workflow': 'mock-planner'}
        async def generate(self, task, payload, schema, **kwargs):
            state = payload['observations'][0]
            field = next(c for c in state['controls'] if c['name'] == 'Frame value')
            step = {'stateId': state['id'], 'controlRef': field['id'], 'action': 'clear', 'value': '', 'recordBinding': ''}
            if task == 'agent_explore':
                value = {'action': 'finish', 'stateId': state['id'], 'controlRef': '', 'value': '', 'question': '', 'reason': 'Native required constraint observed'}
            elif task == 'agent_critic':
                value = {'verdicts': [{'caseIndex': 0, 'decision': 'accept', 'reasons': [], 'evidence': [state['id']]}]}
            else:
                value = {'cases': [{'name': 'Required frame value', 'category': 'Validation', 'expected': 'Empty required field is invalid',
                    'expectationSource': 'native_constraint', 'requirementId': '', 'evidence': [state['id']], 'prerequisites': [],
                    'testData': [], 'setupSteps': [], 'steps': [step], 'assertions': [{**step, 'action': 'check_invalid'}], 'cleanupSteps': []}], 'questions': []}
            return {'value': value, 'metadata': {'inputTokens': 10, 'outputTokens': 10}}
    store = RecordStore(url, 'v2-lifecycle-' + uuid.uuid4().hex)
    try:
        await store.initialize()
        service = GeneralizedAgent(store, Model())
        session = await service.create(controlled_site[0], 'Check the required frame field', True, False, {})
        session = await service.advance(session['id'])
        assert session['status'] == 'completed', session.get('error')
        restarted = GeneralizedAgent(store, Model())
        restored = await store.get_record('page_agent', session['id'])
        case = restored['cases'][0]
        saved = await restarted.publish(session['id'], case['id'], {'reviewed': True})
        again = await restarted.publish(session['id'], case['id'], {'reviewed': True})
        assert saved['id'] == again['id']
        assert len(await store.list_test_revisions(saved['id'])) == 1
        result = await execute_grounded(saved, {}, store)
        assert result['status'] == 'passed'
        assert (await store.get_record('run', result['savedRunId']))['result']['planDigest'] == saved['plan']['digest']
        assert controlled_site[1] == []
    finally:
        pool = await store._pool()
        await pool.execute('DELETE FROM test_revisions WHERE team_id=$1', store.team_id)
        await pool.execute('DELETE FROM records WHERE team_id=$1', store.team_id)
        await pool.execute('DELETE FROM teams WHERE id=$1', store.team_id)
        await store.close()
