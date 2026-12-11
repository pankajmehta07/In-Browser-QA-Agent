import os
import uuid

import pytest
import pytest_asyncio

from backend.storage import RecordStore
from backend.agent_state import AgentState


@pytest_asyncio.fixture
async def store():
    url = os.getenv('QA_TEST_DATABASE_URL')
    if not url:
        pytest.skip('Use an isolated PostgreSQL database.')
    instance = RecordStore(url, team_id='pytest-' + str(uuid.uuid4()))
    await instance.initialize()
    try:
        yield instance
    finally:
        pool = await instance._pool()
        await pool.execute('DELETE FROM agent_snapshots WHERE team_id=$1', instance.team_id)
        await pool.execute('DELETE FROM records WHERE team_id=$1', instance.team_id)
        await pool.execute('DELETE FROM test_revisions WHERE team_id=$1', instance.team_id)
        await pool.execute('DELETE FROM teams WHERE id=$1', instance.team_id)
        await instance.close()


@pytest.mark.asyncio
async def test_append_only_snapshots_round_trip_and_survive_revisions(store):
    state = {'id': 'state', 'controls': [{'id': 'button', 'name': 'Open'}], 'path': []}
    session = {'id': 'session', 'status': 'queued', 'graph': {'states': [state], 'edges': []}, 'controls': state['controls']}
    await store.put_record('page_agent', 'session', session)
    pool = await store._pool()
    raw = store._decode(await pool.fetchval("SELECT data FROM records WHERE team_id=$1 AND kind='page_agent'", store.team_id))
    assert raw['graph']['states'] == []
    assert raw['_storageGraph']['version'] == 2
    assert await store.get_record('page_agent', 'session') == session
    await store.put_record('page_agent', 'session', {**session, 'status': 'running'})
    assert await pool.fetchval('SELECT count(*) FROM agent_snapshots WHERE team_id=$1', store.team_id) == 1
    revised = {**state, 'title': 'New observation revision'}
    updated = {**session, 'graph': {'states': [revised], 'edges': []}}
    await store.put_record('page_agent', 'session', updated)
    assert await pool.fetchval('SELECT count(*) FROM agent_snapshots WHERE team_id=$1', store.team_id) == 2
    assert (await store.get_records('page_agent', ['session']))['session'] == updated
    assert (await store.list_records('page_agent', 10))[0] == updated
    async with AgentState(store).transaction('session') as tx:
        assert await tx.get('page_agent', 'session') == updated
    assert await store.delete_record('page_agent', 'session')
    assert await pool.fetchval('SELECT count(*) FROM agent_snapshots WHERE team_id=$1', store.team_id) == 0


@pytest.mark.asyncio
async def test_cache_retention_is_bounded_and_never_deletes_journals_or_budgets(store):
    for kind in ('ai_cache', 'agent_cache', 'agent_model', 'agent_budget', 'agent_reservation', 'agent_observation', 'job'):
        await store.put_record(kind, 'old', {'expires': 1})
    await store.put_record('ai_cache', 'future', {'expires': 1000})
    await store.put_record('ai_cache', 'malformed', {'expires': 'bad'})
    assert await store.prune_caches(now=10, limit=2) == 2
    assert await store.prune_caches(now=10, limit=2) == 1
    assert await store.get_record('agent_budget', 'old')
    assert await store.get_record('agent_reservation', 'old')
    assert await store.get_record('agent_observation', 'old')
    assert await store.get_record('job', 'old')
    assert await store.get_record('ai_cache', 'future')
    assert await store.get_record('ai_cache', 'malformed')


@pytest.mark.asyncio
async def test_native_runtime_affinity_rejects_a_second_api_owner(store):
    other = RecordStore(store.database_url, store.team_id)
    try:
        await store.acquire_runtime()
        with pytest.raises(RuntimeError, match='API process'):
            await other.acquire_runtime()
        await store.release_runtime()
        await other.acquire_runtime()
        await other.release_runtime()
    finally:
        await other.close()


@pytest.mark.asyncio
async def test_snapshot_and_checkpoint_rollback_together_and_missing_evidence_fails_closed(store):
    state = {'id': 'state', 'controls': []}
    session = {'id': 's', 'status': 'queued', 'graph': {'states': [state]}, 'controls': []}
    with pytest.raises(RuntimeError):
        async with AgentState(store).transaction('s') as tx:
            await tx.put('page_agent', 's', session)
            raise RuntimeError('interrupted transaction')
    pool = await store._pool()
    assert await store.get_record('page_agent', 's') is None
    assert await pool.fetchval('SELECT count(*) FROM agent_snapshots WHERE team_id=$1', store.team_id) == 0
    await store.put_record('page_agent', 's', session)
    await pool.execute('DELETE FROM agent_snapshots WHERE team_id=$1', store.team_id)
    with pytest.raises(ValueError, match='snapshot is missing'):
        await store.get_record('page_agent', 's')


@pytest.mark.asyncio
async def test_restart_fails_orphaned_work_without_replaying_or_clearing_uncertainty(store):
    await store.put_record('job', 'running', {'id': 'running', 'kind': 'page_agent', 'status': 'running', 'sourceSessionId': 's'})
    await store.put_record('job', 'queued', {'id': 'queued', 'kind': 'run', 'status': 'queued'})
    await store.put_record('page_agent', 's', {'id': 's', 'status': 'running', 'agentVersion': 3,
        'inFlightAction': {'id': 'uncertain'}, 'graph': {'states': []}})
    await store.put_record('agent_lease', 's', {'owner': 'lost', 'until': 99999999999})
    await store.put_record('page_agent', 'native', {'id': 'native', 'agentVersion': 4, 'status': 'waiting_for_user',
        'pending': {'id': 'stale-prompt'}, 'pendingAction': {'action': 'click', 'target': 'Create'}})
    with pytest.raises(RuntimeError):
        await store.recover_interrupted_jobs()
    await store.acquire_runtime()
    await store.recover_interrupted_jobs()
    assert (await store.get_record('job', 'running'))['status'] == 'failed'
    assert (await store.get_record('job', 'queued'))['status'] == 'queued'
    session = await store.get_record('page_agent', 's')
    assert session['status'] == 'failed' and session['inFlightAction']['id'] == 'uncertain'
    assert await store.get_record('agent_lease', 's') is None
    native = await store.get_record('page_agent', 'native')
    assert native['status'] == 'interrupted' and native['pending'] is None
    assert native['pendingAction']['target'] == 'Create'
