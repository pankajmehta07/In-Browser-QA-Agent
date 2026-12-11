import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from backend.tests.test_page_agent import MemoryStore


def test_reporting_does_not_confuse_drafts_blockers_and_passed_tests():
    from backend.agent_outcome import session_outcome
    base = {'status': 'completed', 'cases': [{'id': 'draft', 'status': 'ready'}]}
    assert session_outcome(base)['status'] == 'drafts_ready'
    assert session_outcome(base)['executed'] == 0
    blocked = {**base, 'cases': [{'lastRun': {'status': 'blocked', 'steps': []}}]}
    assert session_outcome(blocked)['blocked'] == 1
    assert session_outcome(blocked)['executed'] == 0
    assert session_outcome({**base, 'stopReason': 'action_limit'})['status'] == 'partial'
    failed = {**base, 'cases': [{'lastRun': {'status': 'failed', 'steps': [{'phase': 'assertion', 'status': 'failed'}]}}]}
    assert session_outcome(failed)['status'] == 'tests_failed'
    uncertain = {**failed, 'inFlightAction': {'action': 'click'}}
    assert session_outcome(uncertain)['status'] == 'uncertain'
    precondition = {**base, 'cases': [{'lastRun': {'status': 'failed', 'steps': [
        {'status': 'failed', 'failureKind': 'target_or_policy_precondition'}]}}]}
    report = session_outcome(precondition)
    assert report['executed'] == 0 and report['blocked'] == 1 and report['failed'] == 0


def test_objective_coverage_does_not_count_blocked_runs_as_executed():
    from backend.agent_outcome import refresh_objectives
    session = {'objectives': [{'text': 'Search'}], 'cases': [{'id': 'one', 'draft': {'objectives': ['Search']},
        'lastRun': {'status': 'blocked', 'steps': []}}]}
    refresh_objectives(session)
    assert session['objectives'][0]['status'] != 'executed'
    assert session['objectives'][0]['outcome'] == 'blocked'


@pytest.mark.asyncio
async def test_v3_limit_retains_partial_reason_without_claiming_success():
    from backend.agent_v3 import AdaptiveAgent
    from backend.tests.test_agent_v3_runtime import Ai, Browser, Store
    agent = AdaptiveAgent(Store(), Ai(), browser_factory=Browser)
    row = await agent.create('https://site.test/', 'Open details', True, False, {'maxActions': 1})
    result = await agent.advance(row['id'])
    assert 'limit' in result.get('stopReason', '')
    assert result['outcome']['status'] == 'partial'


@pytest.mark.asyncio
async def test_binding_normalizes_unicode_but_never_guesses_or_accepts_duplicates():
    from backend.agent_v3_browser import AdaptiveBrowser
    from backend.agent_browser import StaleControlError
    browser = AdaptiveBrowser.__new__(AdaptiveBrowser)
    browser.locate = AsyncMock()
    state = {'controls': [{'id': 'one', 'name': 'Cafe\u0301   RE\u0301SUME\u0301', 'role': 'button'}]}
    intent = {'name': 'Café Résumé', 'role': 'button'}
    assert (await browser.resolve_intent(intent, state))['id'] == 'one'
    with pytest.raises(StaleControlError):
        await browser.resolve_intent(intent, {'controls': state['controls'] * 2})
    with pytest.raises(StaleControlError):
        await browser.resolve_intent({'name': 'New project', 'role': 'button'}, {'controls': [{'name': 'Create project', 'role': 'button'}]})


@pytest.mark.asyncio
async def test_legacy_feedback_is_queued_revision_bound_and_never_updates_published_test():
    from backend.page_agent import PageAgentService
    from backend.agent_feedback import feedback_digest
    class Ai:
        calls = 0
        async def generate(self, _task, payload, schema, **_):
            self.calls += 1
            raw = copy.deepcopy(payload['currentDraft'])
            raw.update(name='Login smoke revised', objectiveId='', priority='P2', testType='Functional',
                assertion={'action': 'check_visible', 'target': 'Login', 'value': ''})
            for step in raw['steps']: step.setdefault('value', '')
            return {'value': {'summary': 'Focused smoke check', 'cases': [raw]}, 'metadata': {}}
    store = MemoryStore(); ai = Ai(); service = PageAgentService(store, ai)
    row = await service.create('http://127.0.0.1:5173/', 'Inspect login')
    row.update(status='completed', stage='review', controls=[{'name': 'Login', 'role': 'button', 'tag': 'button'}],
        cases=[{'id': 'one', 'name': 'Login smoke', 'category': 'Rendering', 'expected': 'Login visible',
            'setupSteps': [], 'steps': [{'action': 'check_visible', 'target': 'Login'}], 'cleanupSteps': [], 'savedTestId': 'published'}])
    await store.put_record('test', 'published', {'id': 'published', 'name': 'Original published version'})
    await store.put_record('page_agent', row['id'], row)
    with pytest.raises(ValueError, match='changed'):
        await service.refine_case(row['id'], 'one', 'Make this focused', 'stale')
    queued = await service.refine_case(row['id'], 'one', 'Make this focused', feedback_digest(row['cases'][0]))
    assert queued['status'] == 'queued' and ai.calls == 0
    done = await service.advance(row['id'])
    assert done['status'] == 'completed', done.get('error')
    draft = done['cases'][0]
    assert draft['id'] == 'one'
    assert draft['name'] == 'Login smoke revised'
    assert not draft.get('savedTestId')
    assert all(isinstance(warning, str) for warning in draft['warnings'])
    assert draft['revisionHistory'][0]['savedTestId'] == 'published'
    assert (await store.get_record('test', 'published'))['name'] == 'Original published version'
    assert not await store.list_records('run', 100)


@pytest.mark.asyncio
async def test_feedback_ignores_old_trial_results_after_revision():
    from backend.page_agent import PageAgentService
    store = MemoryStore(); service = PageAgentService(store, None)
    row = await service.create('http://127.0.0.1:5173/', 'Inspect login')
    row.update(status='completed', stage='review', cases=[{'id': 'one', 'name': 'Revised', 'revision': 2,
        'expected': 'Login visible', 'steps': [{'action': 'check_visible', 'target': 'Login'}], 'setupSteps': [], 'cleanupSteps': []}])
    await store.put_record('page_agent', row['id'], row)
    await store.put_record('agent_draft_status', row['id'] + ':one', {'id': 'old-job', 'draftRunId': 'old'})
    await store.put_record('job', 'old-job', {'status': 'completed', 'result': {'status': 'passed', 'steps': [{'status': 'passed'}]}})
    viewed = await service.get(row['id'])
    assert 'lastDraftRun' not in viewed['cases'][0]
    assert viewed['outcome']['executed'] == 0


@pytest.mark.asyncio
async def test_v2_feedback_reuses_evidence_and_demotes_changed_expectation():
    from backend.page_agent import PageAgentService
    from backend.agent_feedback import feedback_digest
    from backend.agent_v2 import GeneralizedAgent
    from backend.tests.test_agent_pipeline import PipelineAi, FakeBrowser
    class Ai(PipelineAi):
        async def generate(self, task, payload, schema, **kwargs):
            if 'currentDraft' not in payload: return await super().generate(task, payload, schema, **kwargs)
            revised = copy.deepcopy(payload['currentDraft'])
            revised.update(name='Revised title validation', expected='Updated outcome', expectationSource='observed')
            return {'value': {'draft': revised, 'summary': 'Updated selected draft'}, 'metadata': {'inputTokens': 10, 'outputTokens': 10}}
    store = MemoryStore(); ai = Ai(); service = PageAgentService(store, ai)
    row = await GeneralizedAgent(store, ai, browser_factory=FakeBrowser).create('https://staging.example/', 'Check title', True, False, {'exploration': 'model'})
    done = await GeneralizedAgent(store, ai, browser_factory=FakeBrowser).advance(row['id'])
    case = done['cases'][0]; before = copy.deepcopy(done['graph'])
    await service.refine_case(row['id'], case['id'], 'Clarify the expected outcome', feedback_digest(case))
    revised = await service.advance(row['id'])
    assert revised['status'] == 'completed', revised.get('error')
    assert revised['graph'] == before
    assert revised['cases'][0]['draft']['expectationSource'] == 'hypothesis'
    assert revised['cases'][0]['revisionHistory']


@pytest.mark.asyncio
async def test_worker_resumes_queued_legacy_feedback_after_provider_pause():
    from backend.jobs import JobService
    from backend.tests.test_agent_waiting import WaitingQueue as QueueStore
    store = QueueStore()
    await store.put_record('page_agent', 'legacy', {'id': 'legacy', 'status': 'waiting_for_provider', 'retryAt': 0,
        'providerWaitId': 'feedback-one', 'draftRefinement': {'caseId': 'one'}})
    jobs = JobService(store, AsyncMock())
    await jobs.resume_waiting_agents()
    await jobs.resume_waiting_agents()
    queued = await store.list_records('job', 100)
    assert len(queued) == 1
    assert (await store.read_secret('job:' + queued[0]['id']))['sessionId'] == 'legacy'


@pytest.mark.asyncio
async def test_repeated_branch_does_not_end_discovery_or_replay_cached_actions():
    from backend.agent_v3 import AdaptiveAgent
    from backend.tests.test_agent_v3_runtime import Store, Browser
    class Links(Browser):
        actions = []
        async def observe(self):
            return {'id': 'root', 'structuralKey': 'root', 'url': 'https://site.test/', 'navigationUrl': 'https://site.test/',
                'title': 'Links', 'controls': [{'id': key, 'name': key, 'rawName': key, 'role': 'link', 'tag': 'a',
                    'href': 'https://site.test/#' + key, 'selector': '#' + key, 'navigation': True, 'inForm': False,
                    'disabled': False, 'record': '', 'options': []} for key in ['first', 'second']]}
        async def act(self, step, control): self.actions.append(control['id'])
    class Ai:
        api_key = 'fixture'; models = {'workflow': 'fixture-model'}
        calls = 0
        async def generate(self, _task, payload, schema, **_):
            self.calls += 1
            chosen = ['first', 'first', 'second', None][min(self.calls - 1, 3)]
            return {'value': {'objectives': [], 'cases': [], 'complete': chosen is None, 'explore':
                {'stateId': payload['observations'][0]['id'], 'controlRef': chosen, 'action': 'click', 'value': ''} if chosen else None},
                'metadata': {'inputTokens': 10, 'outputTokens': 10}}
    Links.actions = []; ai = Ai(); agent = AdaptiveAgent(Store(), ai, browser_factory=Links)
    row = await agent.create('https://site.test/', 'Inspect both links', True, False, None)
    done = await agent.advance(row['id'])
    assert done['status'] == 'completed', done.get('error')
    assert Links.actions == ['first', 'second']
    assert sum(s['reason'] == 'repeated_exploration_action' for s in done['graph']['skipped']) == 1
