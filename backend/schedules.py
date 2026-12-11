import math
import uuid
from datetime import datetime, timedelta, timezone


def _now():
    return datetime.now(timezone.utc)


def next_schedule_time(previous, interval_minutes, now=None):
    prior = datetime.fromisoformat(previous.replace("Z", "+00:00"))
    current = now or _now()
    interval = timedelta(minutes=interval_minutes)
    elapsed = max(0, (current - prior).total_seconds())
    steps = math.floor(elapsed / interval.total_seconds()) + 1
    return (prior + interval * steps).isoformat()


class ScheduleService:
    def __init__(self, store, jobs):
        self.store = store
        self.jobs = jobs

    async def create(self, input_data):
        name = str(input_data.get("name") or "").strip()
        ids = input_data.get("testIds")
        minutes = input_data.get("intervalMinutes")
        if not name or len(name) > 120:
            raise ValueError("Name the schedule in 120 characters or fewer.")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 50 or any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
            raise ValueError("Select 1-50 distinct saved tests.")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 15 <= minutes <= 10080:
            raise ValueError("Choose an interval from 15 minutes to 7 days.")
        revisions = {}
        for test_id in ids:
            test = await self.store.get_record("test", test_id)
            if not test:
                raise ValueError("A selected saved test no longer exists.")
            if test.get("generationStatus", "ready") != "ready":
                raise ValueError(f'Review {test["name"]} before scheduling it.')
            plan = test.get("plan") or {}
            if plan.get("prerequisites") or plan.get("variables"):
                raise ValueError(f'Supply prerequisites for {test["name"]} before scheduling it.')
            revisions[test_id] = test["revision"]
        current = _now()
        schedule = {"id": str(uuid.uuid4()), "name": name, "testIds": ids, "testRevisions": revisions,
                    "intervalMinutes": minutes, "enabled": True, "createdAt": current.isoformat(),
                    "nextRunAt": (current + timedelta(minutes=minutes)).isoformat(),
                    "lastJobId": None, "lastTriggeredAt": None}
        return await self.store.put_record("schedule", schedule["id"], schedule)

    async def list(self):
        schedules = await self.store.list_records("schedule", 1000)
        result = []
        for schedule in schedules:
            job = await self.jobs.get(schedule["lastJobId"]) if schedule.get("lastJobId") else None
            result.append({**schedule, "lastJobStatus": job.get("status") if job else None})
        return result

    async def set_enabled(self, schedule_id, enabled):
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be true or false.")
        schedule = await self.store.get_record("schedule", schedule_id)
        if not schedule:
            raise LookupError("Schedule not found.")
        changed = {**schedule, "enabled": enabled}
        if enabled:
            changed["nextRunAt"] = (_now() + timedelta(minutes=schedule["intervalMinutes"])).isoformat()
        return await self.store.put_record("schedule", schedule_id, changed)

    async def delete(self, schedule_id):
        if not await self.store.delete_record("schedule", schedule_id):
            raise LookupError("Schedule not found.")

    async def tick(self, now=None):
        current = now or _now()
        for schedule in await self.store.list_records("schedule", 1000):
            if not schedule.get("enabled") or datetime.fromisoformat(schedule["nextRunAt"].replace("Z", "+00:00")) > current:
                continue
            key = f'schedule:{schedule["id"]}:{schedule["nextRunAt"]}'
            job = await self.jobs.enqueue("suite", {"testIds": schedule["testIds"],
                                                   "testRevisions": schedule["testRevisions"], "reruns": 1}, key)
            await self.store.put_record("schedule", schedule["id"], {**schedule, "lastJobId": job["id"],
                "lastTriggeredAt": current.isoformat(),
                "nextRunAt": next_schedule_time(schedule["nextRunAt"], schedule["intervalMinutes"], current)})
