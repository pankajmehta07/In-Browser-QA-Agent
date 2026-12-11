import pytest

from backend.jobs import JobService


class MemoryStore:
    def __init__(self):
        self.records = {}
        self.secrets = {}
        self.atomic_creations = 0

    async def create_job(self, record, input_data):
        self.atomic_creations += 1
        existing = self.records.get(("job", record["id"]))
        if existing:
            return existing
        self.records[("job", record["id"])] = record
        self.secrets[f'job:{record["id"]}'] = input_data
        return record

    async def get_record(self, kind, record_id):
        return self.records.get((kind, record_id))

    async def put_record(self, kind, record_id, value):
        self.records[(kind, record_id)] = value
        return value

    async def put_secret(self, record_id, value):
        self.secrets[record_id] = value

    async def read_secret(self, record_id):
        return self.secrets.get(record_id)

    async def delete_record(self, kind, record_id):
        return self.secrets.pop(record_id, None) is not None if kind == "secret" else self.records.pop((kind, record_id), None) is not None

    async def claim_job(self):
        queued = next((value for (kind, _), value in self.records.items() if kind == "job" and value["status"] == "queued"), None)
        if queued:
            queued = {**queued, "status": "running"}
            self.records[("job", queued["id"])] = queued
        return queued


@pytest.mark.asyncio
async def test_job_retries_share_one_encrypted_record_and_complete():
    store = MemoryStore()
    seen = []

    async def dispatch(kind, input_data):
        seen.append((kind, input_data))
        return {"status": "passed"}

    jobs = JobService(store, dispatch)
    first = await jobs.enqueue("run", {"instruction": "Click Login.", "password": "private"}, "request-1")
    second = await jobs.enqueue("run", {"instruction": "Click Login.", "password": "private"}, "request-1")
    assert first["id"] == second["id"]
    assert store.atomic_creations == 1
    assert "private" not in str(store.records)
    assert await jobs.run_once()
    finished = await jobs.get(first["id"])
    assert finished["status"] == "completed"
    assert finished["result"] == {"status": "passed"}
    assert seen == [("run", {"instruction": "Click Login.", "password": "private"})]
    assert store.secrets == {}


@pytest.mark.asyncio
async def test_failed_job_records_error_and_removes_secret():
    store = MemoryStore()

    async def dispatch(_kind, _input):
        raise ValueError("The target page did not load.")

    jobs = JobService(store, dispatch)
    queued = await jobs.enqueue("scan", {"targetUrl": "https://example.com"})
    await jobs.run_once()
    finished = await jobs.get(queued["id"])
    assert finished["status"] == "failed"
    assert finished["errorMessage"] == "The target page did not load."
    assert store.secrets == {}


@pytest.mark.asyncio
async def test_cancelled_queued_job_is_not_dispatched():
    store = MemoryStore()
    called = False

    async def dispatch(_kind, _input):
        nonlocal called
        called = True

    jobs = JobService(store, dispatch)
    queued = await jobs.enqueue("scan", {"targetUrl": "https://example.com"})
    cancelled = await jobs.cancel(queued["id"])
    assert cancelled["status"] == "cancelled"
    assert not await jobs.run_once()
    assert not called
