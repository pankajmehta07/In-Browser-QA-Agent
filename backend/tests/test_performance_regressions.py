import asyncio
import copy
import threading

import pytest

from backend.agent_feedback import feedback_digest
from backend.visual_regression import check_visual
from backend.tests.test_visual_regression import png


@pytest.mark.asyncio
async def test_generation_lane_claims_only_declared_kinds_without_sweeping_agents():
    from backend.jobs import JobService

    class Store:
        calls = []

        async def claim_job(self, kinds=None):
            self.calls.append(kinds)
            return None

    store = Store()
    jobs = JobService(store, None)
    assert not await jobs.run_once(kinds=['workflow', 'summary'], resume_agents=False)
    assert store.calls == [['workflow', 'summary']]


@pytest.mark.asyncio
async def test_worker_shutdown_does_not_reenter_after_dispatch_cancellation():
    from backend.jobs import JobService
    from backend.tests.test_jobs import MemoryStore
    store = MemoryStore()
    entered = asyncio.Event()
    stop = asyncio.Event()

    async def dispatch(kind, data):
        entered.set()
        await asyncio.Event().wait()

    jobs = JobService(store, dispatch)
    job = await jobs.enqueue('run', {'instruction': 'Click Login.'})
    worker = asyncio.create_task(jobs.serve(stop))
    await asyncio.wait_for(entered.wait(), 1)
    stop.set()
    worker.cancel()
    await asyncio.wait_for(worker, 1)
    assert (await jobs.get(job['id']))['status'] == 'cancelled'
    assert not store.secrets


@pytest.mark.asyncio
async def test_generation_continues_while_browser_execution_is_busy():
    from backend.jobs import JobService
    from backend.tests.test_jobs import MemoryStore

    class Store(MemoryStore):
        async def claim_job(self, kinds=None):
            for (kind, identity), row in self.records.items():
                if kind == 'job' and row['status'] == 'queued' and row['kind'] in kinds:
                    row = {**row, 'status': 'running'}
                    self.records[(kind, identity)] = row
                    return row

    entered, release, generated, stop = (asyncio.Event() for _ in range(4))

    async def dispatch(kind, data):
        if kind == 'run':
            entered.set()
            await release.wait()
        else:
            await entered.wait()
            generated.set()
        return {'status': 'passed'}

    jobs = JobService(Store(), dispatch)
    run = await jobs.enqueue('run', {})
    await jobs.enqueue('workflow', {})
    workers = [asyncio.create_task(jobs.serve(stop, kinds=kinds, resume_agents=False))
        for kinds in (JobService.EXECUTION_KINDS, JobService.GENERATION_KINDS)]
    try:
        await asyncio.wait_for(generated.wait(), 1)
        assert (await jobs.get(run['id']))['status'] == 'running'
    finally:
        stop.set()
        release.set()
        for worker in workers:
            await asyncio.wait_for(worker, 1)


def test_session_storage_elides_only_exact_duplicate_controls():
    from backend.storage import RecordStore
    controls = [{'id': 'c', 'name': 'Search'}]
    session = {'id': 's', 'controls': controls, 'graph': {'states': [{'id': 'one', 'controls': controls}]}}
    stored = RecordStore._encode_record('page_agent', session)
    assert 'controls' not in stored
    assert RecordStore._decode(stored) == session
    decoded = RecordStore._decode(stored)
    decoded['controls'][0]['name'] = 'runtime annotation'
    assert decoded['graph']['states'][0]['controls'][0]['name'] == 'Search'
    assert session['controls'] == controls
    different = {**session, 'controls': [*controls, {'id': 'legacy'}]}
    assert RecordStore._encode_record('page_agent', different) == different
    assert RecordStore._encode_record('test', session) == session


@pytest.mark.asyncio
async def test_ai_status_uses_usage_aggregate_and_keeps_authoritative_ledger():
    from backend.ai_service import AiService

    class Store:
        async def ai_usage_totals(self, today):
            return [{'task': 'workflow', 'model': 'test', 'requests': 1200, 'inputTokens': 1200,
                'outputTokens': 1200, 'budgetTokens': 2400, 'audioSeconds': 0}]

        async def get_record(self, kind, identity):
            assert kind == 'agent_budget'
            return {'charged': 3000, 'pending': 600}

    status = await AiService(Store(), api_key='test').status()
    assert status['dailyActualTokens'] == 2400
    assert status['dailyChargedTokens'] == 3000
    assert status['dailyPendingTokens'] == 600
    assert status['today'][0]['requests'] == 1200


@pytest.mark.asyncio
async def test_provider_sweep_uses_due_projection_not_full_sessions():
    from backend.jobs import JobService

    class Store:
        async def due_agent_sessions(self, now):
            return [{'id': 's', 'agentVersion': 3, 'status': 'waiting_for_provider', 'retryAt': now - 1}]

        async def get_record(self, kind, identity):
            assert kind == 'agent_lease'
            return None

    jobs = JobService(Store(), None)
    queued = []

    async def enqueue(*args):
        queued.append(args)

    jobs.enqueue = enqueue
    await jobs.resume_waiting_agents()
    assert queued[0][:2] == ('page_agent', {'sessionId': 's'})


@pytest.mark.asyncio
async def test_ai_cache_hit_has_one_read_and_still_validates(monkeypatch):
    import time
    from backend.ai_service import AiService

    monkeypatch.delenv('AGENT_EVALUATION_NO_CACHE', raising=False)

    class Store:
        calls = []

        async def get_record(self, kind, identity):
            self.calls.append(kind)
            return {'expires': time.time() + 60, 'value': {'ok': True}, 'metadata': {}}

    store = Store()
    ai = AiService(store, api_key='test')
    validated = []
    result = await ai.generate('workflow', {}, {'type': 'object'}, validate=lambda value: validated.append(value) or value)
    assert store.calls == ['ai_cache']
    assert validated == [{'ok': True}]
    assert result['metadata']['cacheHit']


@pytest.mark.asyncio
async def test_trials_are_loaded_in_two_batches_and_stale_results_are_not_attached():
    from backend.agent_feedback import attach_trials

    cases = [{'id': str(i), 'name': 'case ' + str(i)} for i in range(20)]
    stale = copy.deepcopy(cases[0])
    stale['name'] = 'old revision'
    rows = {'agent_draft_status': {
        's:' + c['id']: {'id': 'job:' + c['id'], 'feedbackDigest': feedback_digest(stale if i == 0 else c)}
        for i, c in enumerate(cases)},
        'job': {'job:' + c['id']: {'status': 'completed', 'result': {'status': 'passed', 'secret': 'hidden',
            'steps': [{'status': 'passed', 'value': 'hidden'}]}} for c in cases}}

    class Store:
        calls = []

        async def get_records(self, kind, ids):
            self.calls.append((kind, ids))
            return {key: rows[kind][key] for key in ids if key in rows[kind]}

    store = Store()
    cases[0]['lastDraftRun'] = {'id': 'stale'}
    await attach_trials(store, {'id': 's'}, cases)
    assert len(store.calls) == 2
    assert len(store.calls[1][1]) == 19
    assert 'lastDraftRun' not in cases[0]
    assert cases[1]['lastDraftRun']['jobStatus'] == 'completed'
    assert cases[1]['draftTrialResult'] == {'status': 'passed', 'steps': [{'status': 'passed'}]}


@pytest.mark.asyncio
async def test_visual_comparison_runs_off_event_loop(tmp_path, monkeypatch):
    import backend.visual_regression as visual

    class Page:
        async def screenshot(self, **kwargs):
            return png('green')

    arguments = dict(test_id='00000000-0000-0000-0000-000000000001', target_url='https://example.com', directory=tmp_path)
    await check_visual(Page(), **arguments)
    original = visual.compare_png
    event_thread = threading.get_ident()
    threads = []

    def comparison(*args):
        threads.append(threading.get_ident())
        return original(*args)

    monkeypatch.setattr(visual, 'compare_png', comparison)
    assert (await check_visual(Page(), **arguments))['status'] == 'matched'
    assert threads and threads[0] != event_thread
