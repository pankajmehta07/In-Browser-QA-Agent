import httpx
import pytest
from backend.tests.test_deferred_storage import store
from backend.app import create_app


@pytest.mark.asyncio
async def test_keyset_pages_search_filters_and_legacy_rest_shape(store):
    for index in range(5):
        await store.put_record('test', str(index), {'id': str(index), 'name': 'नेपाल ' + str(index),
            'instruction': 'Find needle' if index % 2 else 'Other', 'category': 'Search' if index % 2 else 'Smoke'})
    first = await store.page_records('test', limit=2)
    second = await store.page_records('test', limit=2, cursor=first['nextCursor'])
    third = await store.page_records('test', limit=2, cursor=second['nextCursor'])
    assert len({row['id'] for page in (first, second, third) for row in page['items']}) == 5
    assert third['nextCursor'] is None
    assert first['total'] == 5
    assert (await store.page_records('test', search='needle', category='Search'))['filteredTotal'] == 2
    assert (await store.page_records('test', search='नेपाल'))['filteredTotal'] == 5
    with pytest.raises(ValueError):
        await store.page_records('run', cursor=first['nextCursor'])
    with pytest.raises(ValueError):
        await store.page_records('test', cursor='bad')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(store=store, hosted=False)), base_url='http://test') as client:
        assert isinstance((await client.get('/tests')).json(), list)
        paged = (await client.get('/tests?pageSize=2')).json()
        assert paged['total'] == 5 and len(paged['items']) == 2
        catalog = (await client.get('/tests?catalog=true')).json()
        assert len(catalog['items']) == 5
        assert all('instruction' not in row for row in catalog['items'])
        assert (await client.get('/tests?pageSize=10000')).status_code == 400


@pytest.mark.asyncio
async def test_run_page_excludes_large_results_and_detail_remains_available(store):
    await store.put_record('run', 'old', {'id': 'old', 'status': 'failed', 'wasHealed': True, 'result': {'steps': [{'value': 'evidence'}]}})
    page = await store.page_records('run', status='healed')
    assert page['items'][0]['id'] == 'old'
    assert 'result' not in page['items'][0]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(store=store, hosted=False)), base_url='http://test') as client:
        assert (await client.get('/runs/old')).json()['result']['steps']
