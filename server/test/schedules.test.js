import test from "node:test";
import assert from "node:assert/strict";
import { nextScheduleTime, tickSchedules } from "../src/schedules.js";

test("schedule time advances past a missed interval without replaying missed runs", () => {
  assert.equal(nextScheduleTime("2026-10-20T10:00:00.000Z", 60, new Date("2026-10-20T13:15:00.000Z")), "2026-10-20T14:00:00.000Z");
});

test("due schedule enqueues once with a stable request key and records the trigger", async () => {
  let saved = { id: "schedule-a", enabled: true, testIds: ["test-a"], testRevisions: { "test-a": 2 }, intervalMinutes: 60, nextRunAt: "2026-10-20T10:00:00.000Z" };
  const submitted = [];
  const repository = {
    due: async now => saved.enabled && saved.nextRunAt <= now.toISOString() ? [{ teamId: "team-a", ...saved }] : [],
    get: async () => saved,
    put: async value => { saved = value; },
    withinTeam: async (_teamId, work) => work(),
  };
  const enqueue = async (kind, input, key) => { submitted.push({ kind, input, key }); return { id: "job-a" }; };
  const now = new Date("2026-10-20T10:01:00.000Z");
  await tickSchedules({ now, repository, enqueue });
  await tickSchedules({ now, repository, enqueue });
  assert.deepEqual(submitted, [{ kind: "suite", input: { testIds: ["test-a"], testRevisions: { "test-a": 2 }, reruns: 1 }, key: "schedule:schedule-a:2026-10-20T10:00:00.000Z" }]);
  assert.equal(saved.lastJobId, "job-a");
  assert.equal(saved.nextRunAt, "2026-10-20T11:00:00.000Z");
});

test("one failed schedule does not prevent other due schedules", async () => {
  const updated = [];
  await tickSchedules({ now: new Date("2026-10-20T10:01:00.000Z"), repository: {
    due: async () => ["broken", "healthy"].map(id => ({ teamId: "team-a", id, enabled: true, nextRunAt: "2026-10-20T10:00:00.000Z" })),
    get: async id => ({ id, enabled: true, nextRunAt: "2026-10-20T10:00:00.000Z", intervalMinutes: 60, testIds: [id] }),
    put: async value => updated.push(value.id),
    withinTeam: async (_id, work) => work(),
  }, enqueue: async (_kind, input) => {
    if (input.testIds[0] === "broken") throw new Error("Queue unavailable for one schedule");
    return { id: "healthy-job" };
  }, onError: () => {} });
  assert.deepEqual(updated, ["healthy"]);
});
