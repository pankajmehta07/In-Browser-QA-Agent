from datetime import datetime, timezone

import pytest

from backend.schedules import ScheduleService, next_schedule_time


class Store:
    def __init__(self):
        self.records = {}

    async def get_record(self, kind, key):
        return self.records.get((kind, key))

    async def put_record(self, kind, key, value):
        self.records[(kind, key)] = value
        return value

    async def list_records(self, kind, _limit):
        return [value for (record_kind, _), value in self.records.items() if record_kind == kind]

    async def delete_record(self, kind, key):
        return self.records.pop((kind, key), None) is not None


@pytest.mark.asyncio
async def test_schedule_pins_ready_test_revision_and_enqueues_due_suite_once():
    store = Store()
    store.records[("test", "test-1")] = {"id": "test-1", "name": "Login", "revision": 3,
                                           "generationStatus": "ready", "plan": {"prerequisites": [], "variables": []}}
    called = []

    class Jobs:
        async def enqueue(self, kind, payload, key):
            called.append((kind, payload, key))
            return {"id": "job-1"}

    service = ScheduleService(store, Jobs())
    saved = await service.create({"name": "Daily", "testIds": ["test-1"], "intervalMinutes": 15})
    assert saved["testRevisions"] == {"test-1": 3}
    saved["nextRunAt"] = "2026-01-01T00:00:00+00:00"
    await store.put_record("schedule", saved["id"], saved)
    now = datetime(2026, 1, 1, 0, 16, tzinfo=timezone.utc)
    await service.tick(now)
    await service.tick(now)
    assert len(called) == 1
    assert called[0][0] == "suite"
    assert called[0][1]["testRevisions"] == {"test-1": 3}


def test_schedule_next_time_skips_missed_intervals():
    assert next_schedule_time("2026-01-01T00:00:00+00:00", 15,
                              datetime(2026, 1, 1, 0, 31, tzinfo=timezone.utc)) == "2026-01-01T00:45:00+00:00"
