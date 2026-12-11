import pytest
import asyncio
from backend.tests.test_deferred_storage import store
from backend.jobs import JobService


@pytest.mark.asyncio
async def test_scopes_follow_pinned_revisions_not_a_concurrently_edited_test():
    from backend.job_scopes import execution_scopes
    class Store:
        async def get_record(self, kind, identity):
            return {'id': identity, 'revision': 2, 'targetUrl': 'https://new.test/'}
        async def list_test_revisions(self, identity):
            return [{'id': identity, 'revision': 1, 'targetUrl': 'https://reviewed.test/'}]
    assert await execution_scopes(Store(), 'run', {'testId': 'id', 'testRevision': 1}) == ['origin:https://reviewed.test']


@pytest.mark.asyncio
async def test_atomic_claims_and_shared_api_dependencies_cannot_overlap(store):
    jobs = JobService(store, None)
    for identity in ('a', 'b'):
        await store.put_record('page_agent', identity, {'id': identity, 'status': 'queued',
            'targetUrl': 'https://' + identity + '.test/', 'authorization': {'apiOrigins': ['https://shared.test']}})
        await jobs.enqueue('page_agent', {'sessionId': identity})
    claims = await asyncio.gather(*(store.claim_job(kinds=JobService.EXECUTION_KINDS) for _ in range(2)))
    assert sum(record is not None for record in claims) == 1


@pytest.mark.asyncio
async def test_selected_suite_uses_its_queued_revision_after_a_test_edit(store):
    saved = await store.save_test({'name': 'Pinned', 'instruction': 'Click Open.', 'targetUrl': 'https://reviewed.test/'})
    jobs = JobService(store, None)
    queued = await jobs.enqueue('suite', {'testIds': [saved['id']]})
    await store.update_test(saved['id'], {**saved, 'targetUrl': 'https://changed.test/'}, expected_revision=1)
    inputs = await store.read_secret('job:' + queued['id'])
    assert inputs['testRevisions'] == {saved['id']: 1}
    assert (await store.get_record('job', queued['id']))['executionScopes'] == ['origin:https://reviewed.test']
    assert (await store.pinned_tests(inputs['testRevisions']))[saved['id']]['targetUrl'] == 'https://reviewed.test/'


@pytest.mark.asyncio
async def test_unrelated_sites_can_run_but_same_site_waits(store):
    jobs = JobService(store, None)
    first = await jobs.enqueue('run', {'targetUrl': 'https://one.test/a'})
    second = await jobs.enqueue('run', {'targetUrl': 'https://one.test/b'})
    third = await jobs.enqueue('run', {'targetUrl': 'https://two.test/'})
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == first['id']
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == third['id']
    assert await store.claim_job(kinds=JobService.EXECUTION_KINDS) is None
    await store.put_record('job', first['id'], {**first, 'status': 'completed'})
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == second['id']


@pytest.mark.asyncio
async def test_unknown_scopes_and_uncertain_native_actions_fail_closed(store):
    jobs = JobService(store, None)
    await store.put_record('page_agent', 'native', {'id': 'native', 'agentVersion': 4,
        'status': 'interrupted', 'executionScopes': ['origin:https://one.test'],
        'pendingAction': {'action': 'click'}, 'uncertainAction': True})
    blocked = await jobs.enqueue('run', {'targetUrl': 'https://one.test/'})
    allowed = await jobs.enqueue('run', {'targetUrl': 'https://two.test/'})
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == allowed['id']
    assert await store.claim_job(kinds=JobService.EXECUTION_KINDS) is None
    await store.put_record('job', allowed['id'], {**allowed, 'status': 'completed'})
    await store.delete_record('page_agent', 'native')
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == blocked['id']
    unknown = await jobs.enqueue('suite', {})
    assert await store.claim_job(kinds=JobService.EXECUTION_KINDS) is None
    await store.put_record('job', blocked['id'], {**blocked, 'status': 'completed'})
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == unknown['id']


@pytest.mark.asyncio
async def test_inspection_acknowledgement_releases_scope_without_clearing_the_journal(store):
    from backend.job_scopes import acknowledge_scope
    row = {'id': 'native', 'status': 'interrupted', 'agentVersion': 4, 'updatedAt': 'before',
        'executionScopes': ['origin:https://one.test'], 'uncertainAction': True,
        'actionCount': 1, 'pendingAction': {'action': 'click', 'target': 'Create'}}
    await store.put_record('page_agent', 'native', row)
    jobs = JobService(store, None)
    queued = await jobs.enqueue('run', {'targetUrl': 'https://one.test/'})
    assert await store.claim_job(kinds=JobService.EXECUTION_KINDS) is None
    with pytest.raises(ValueError):
        await acknowledge_scope(store, 'native', 'before', False)
    with pytest.raises(ValueError):
        await acknowledge_scope(store, 'native', 'stale', True)
    acknowledged = await acknowledge_scope(store, 'native', 'before', True)
    assert acknowledged['pendingAction'] == row['pendingAction']
    assert acknowledged['uncertainAction'] is True
    assert acknowledged['status'] == 'interrupted'
    assert (await store.claim_job(kinds=JobService.EXECUTION_KINDS))['id'] == queued['id']
    await store.put_record('job', queued['id'], {**queued, 'status': 'completed'})
    changed = {**acknowledged, 'actionCount': 2}
    await store.put_record('page_agent', 'native', changed)
    await jobs.enqueue('run', {'targetUrl': 'https://one.test/'})
    assert await store.claim_job(kinds=JobService.EXECUTION_KINDS) is None


@pytest.mark.asyncio
async def test_acknowledgement_api_does_not_queue_or_execute_a_job(store):
    import httpx
    from backend.app import create_app
    row = {'id': 'native', 'status': 'interrupted', 'agentVersion': 4, 'updatedAt': 'shown',
        'uncertainAction': True, 'pendingAction': {'action': 'click', 'target': 'Create'}}
    await store.put_record('page_agent', 'native', row)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(store=store, hosted=False)), base_url='http://test') as client:
        rejected = await client.post('/agent/sessions/native/acknowledge-scope', json={'inspected': False, 'expectedUpdatedAt': 'shown'})
        assert rejected.status_code == 400
        accepted = await client.post('/agent/sessions/native/acknowledge-scope', json={'inspected': True, 'expectedUpdatedAt': 'shown'})
        assert accepted.status_code == 200
        assert accepted.json()['pendingAction'] == row['pendingAction']
    assert await store.list_records('job', 100) == []
