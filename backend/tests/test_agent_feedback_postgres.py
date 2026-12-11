import copy
import os
import uuid
import httpx
import pytest


@pytest.mark.asyncio
async def test_feedback_runs_through_http_queue_and_postgres_without_changing_published_plan():
    from backend.app import create_app
    from backend.jobs import JobService
    from backend.page_agent import PageAgentService
    from backend.storage import RecordStore
    dsn = os.getenv('QA_TEST_DATABASE_URL')
    if not dsn: pytest.skip('Requires an isolated PostgreSQL database')
    store = RecordStore(dsn, 'feedback-' + uuid.uuid4().hex)
    class Ai:
        async def generate(self, _task, payload, schema, **_):
            draft = copy.deepcopy(payload['currentDraft'])
            draft.update(name='Revised login rendering', priority='P2', testType='Functional', objectiveId='',
                assertion={'action': 'check_visible', 'target': 'Login', 'value': ''})
            return {'value': {'summary': 'Revised from feedback', 'cases': [draft]}, 'metadata': {}}
    try:
        await store.initialize()
        service = PageAgentService(store, Ai())
        row = await service.create('http://127.0.0.1:5173/', 'Inspect login')
        row.update(status='completed', stage='review', controls=[{'name': 'Login', 'role': 'button', 'tag': 'button'}],
            cases=[{'id': 'case', 'name': 'Login smoke', 'expected': 'Login visible', 'category': 'Rendering', 'savedTestId': 'published',
                'setupSteps': [], 'steps': [{'action': 'check_visible', 'target': 'Login', 'value': ''}], 'cleanupSteps': []}])
        await store.put_record('page_agent', row['id'], row)
        published = {'id': 'published', 'name': 'Original', 'plan': {'digest': 'original-pinned-digest'}}
        await store.put_record('test', 'published', published)
        async def dispatch(kind, data):
            assert kind == 'page_agent'
            return await service.advance(data['sessionId'])
        jobs = JobService(store, dispatch)
        app = create_app(store=store, jobs=jobs, page_agent_service=service, start_worker=False)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://api.test') as client:
            path = '/agent/sessions/' + row['id']
            shown = (await client.get(path)).json()
            queued = await client.post(path + '/cases/case/refine', json={
                'feedback': 'Focus on login rendering', 'intentDigest': shown['cases'][0]['feedbackDigest']})
            assert queued.status_code == 202, queued.text
            assert await jobs.run_once()
            revised = (await client.get(path)).json()
            assert revised['status'] == 'completed', revised.get('error')
            assert revised['cases'][0]['name'] == 'Revised login rendering'
            assert revised['outcome']['executed'] == 0
            assert (await store.get_record('test', 'published')) == published
            assert not await store.list_records('run', 100)
    finally:
        pool = await store._pool()
        await pool.execute('DELETE FROM records WHERE team_id=$1', store.team_id)
        await pool.execute('DELETE FROM teams WHERE id=$1', store.team_id)
        await store.close()
