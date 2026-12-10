import os
import base64
import uuid

import asyncpg
import pytest

from backend.storage import RecordStore


@pytest.mark.asyncio
async def test_postgres_records_revisions_and_metrics():
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    try:
        await store.initialize()
        first = await store.save_test({"name": "Login", "instruction": "Click Login."})
        assert first["revision"] == 1
        assert (await store.get_record("test", first["id"]))["name"] == "Login"
        second = await store.update_test(first["id"], {"name": "Login updated"}, expected_revision=1)
        assert second["revision"] == 2
        assert [entry["revision"] for entry in await store.list_test_revisions(first["id"])] == [2, 1]
        assert (await store.list_records("test", 1000))[0]["name"] == "Login updated"
        saved_run = await store.save_run({"status": "passed", "steps": []})
        assert saved_run["metrics"]["passedExecutions"] == 1
        assert (await store.run_metrics())["totalExecutions"] == 1
        assert await store.delete_record("test", first["id"]) is True
        assert await store.get_record("test", first["id"]) is None
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM test_revisions WHERE team_id=$1", team)
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_member_records_are_scoped_to_the_store_team():
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    try:
        await store.initialize()
        member = await store.upsert_member("a@example.com", "tester")
        assert member == {"subject": "invite:a@example.com", "email": "a@example.com", "role": "tester"}
        assert await store.list_members() == [member]
        assert await store.delete_member(member["subject"])
        assert await store.list_members() == []
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM members WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_job_input_is_encrypted_in_postgres(monkeypatch):
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    monkeypatch.setenv("ENCRYPTION_KEY", base64.b64encode(bytes(range(32))).decode())
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    try:
        await store.initialize()
        await store.put_secret("job:one", {"password": "dont-store-plaintext"})
        raw = await store.get_record("secret", "job:one")
        assert "dont-store-plaintext" not in str(raw)
        assert await store.read_secret("job:one") == {"password": "dont-store-plaintext"}
        assert await store.delete_record("secret", "job:one")
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_postgres_claims_each_queued_job_once():
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    try:
        await store.initialize()
        await store.put_record("job", "one", {"id": "one", "kind": "run", "status": "queued"})
        first = await store.claim_job()
        assert first["id"] == "one"
        assert first["status"] == "running"
        assert await store.claim_job() is None
        assert (await store.get_record("job", "one"))["status"] == "running"
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()


@pytest.mark.asyncio
async def test_atomic_job_creation_keeps_one_encrypted_input(monkeypatch):
    url = os.getenv("QA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QA_TEST_DATABASE_URL to an isolated PostgreSQL database.")
    monkeypatch.setenv("ENCRYPTION_KEY", base64.b64encode(bytes(range(32))).decode())
    team = f"pytest-{uuid.uuid4()}"
    store = RecordStore(database_url=url, team_id=team)
    try:
        await store.initialize()
        record = {"id": "stable", "kind": "run", "status": "queued", "encryptedInput": True}
        first = await store.create_job(record, {"password": "secret"})
        second = await store.create_job({**record, "status": "queued"}, {"password": "different"})
        assert first == second
        assert await store.read_secret("job:stable") == {"password": "secret"}
    finally:
        pool = await store._pool()
        await pool.execute("DELETE FROM records WHERE team_id=$1", team)
        await pool.execute("DELETE FROM teams WHERE id=$1", team)
        await store.close()
