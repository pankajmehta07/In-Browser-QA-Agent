import os
import uuid

import httpx
import pytest

from backend.app import create_app
from backend.storage import RecordStore


@pytest.mark.asyncio
async def test_python_test_library_crud_preserves_dashboard_contract(monkeypatch):
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    await store.initialize()
    app = create_app(start_worker=False, store=store, hosted=False,
                     transport=httpx.MockTransport(lambda _: httpx.Response(599)))
    body = {"name": "Login flow", "instruction": "Click Login.\nCheck that Dashboard is visible.",
            "targetUrl": "http://127.0.0.1:5173/", "variant": "original", "reruns": 1}
    calls = []

    async def fake_parse(instruction, *, target_url):
        calls.append((instruction, target_url))
        return {"steps": [{"action": "click", "target": "Projects"}], "metadata": {"source": "llm"}}

    monkeypatch.setattr("backend.app.parse_with_fallback", fake_parse, raising=False)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
            created = await client.post("/tests", json=body)
            assert created.status_code == 200, created.text
            first = created.json()
            assert first["plan"]["steps"][0] == {"action": "click", "target": "Login"}
            assert first["revision"] == 1
            duplicate_name = await client.post("/tests", json={**body, "name": "login FLOW"})
            assert duplicate_name.status_code == 409
            edited = await client.put(f'/tests/{first["id"]}', json={**body, "name": "Login check", "expectedRevision": 1})
            assert edited.status_code == 200
            assert edited.json()["revision"] == 2
            natural = await client.put(f'/tests/{first["id"]}', json={**body, "name": "Create a project", "instruction": "Please make a new project", "expectedRevision": 2})
            assert natural.status_code == 200
            assert natural.json()["plan"]["steps"] == [{"action": "click", "target": "Projects"}]
            assert calls == [("Please make a new project", "http://127.0.0.1:5173/")]
            moved = await client.put(f'/tests/{first["id"]}', json={**body, "name": "Moved test", "instruction": "Please make a new project", "targetUrl": "http://127.0.0.1:5174/", "expectedRevision": 3})
            assert moved.status_code == 200
            assert calls[-1] == ("Please make a new project", "http://127.0.0.1:5174/")
            conflict = await client.put(f'/tests/{first["id"]}', json={**body, "expectedRevision": 1})
            assert conflict.status_code == 409
            copied = await client.post(f'/tests/{first["id"]}/duplicate', json={})
            assert copied.status_code == 201
            tests = await client.get("/tests")
            assert len(tests.json()) == 2
            deleted = await client.delete(f'/tests/{first["id"]}')
            assert deleted.json() == {"status": "passed", "deletedId": first["id"]}
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM test_revisions WHERE team_id=$1", team)
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_bulk_delete_removes_only_selected_tests_and_revisions():
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    await store.initialize()
    app = create_app(store=store, hosted=False)
    body = {"instruction": "Go to Login.", "targetUrl": "http://127.0.0.1:5173/"}
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test") as client:
            first = (await client.post("/tests", json={**body, "name": "First"})).json()
            second = (await client.post("/tests", json={**body, "name": "Second"})).json()
            untouched = (await client.post("/tests", json={**body, "name": "Untouched"})).json()
            invalid = await client.post("/tests/bulk-delete", json={"testIds": []})
            assert invalid.status_code == 400
            deleted = await client.post("/tests/bulk-delete", json={"testIds": [first["id"], second["id"]]})
            assert deleted.status_code == 200, deleted.text
            assert deleted.json() == {"status": "passed", "deletedIds": [first["id"], second["id"]], "deletedCount": 2}
            assert [item["id"] for item in (await client.get("/tests")).json()] == [untouched["id"]]
            pool = await store._pool()
            assert await pool.fetchval("SELECT count(*) FROM test_revisions WHERE team_id=$1", team) == 1
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM test_revisions WHERE team_id=$1", team)
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()
