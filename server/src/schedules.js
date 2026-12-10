import crypto from "node:crypto";
import { query, getRecord, putRecord, deleteRecord, withTeam, teamId } from "./database.js";
import { enqueueJob } from "./jobService.js";

let timer;
const invalid = message => Object.assign(new Error(message), { statusCode: 400 });
const repository = {
  async due(now) {
    const rows = await query(`SELECT team_id,data FROM records WHERE kind='schedule'
      AND data->>'enabled'='true' AND (data->>'nextRunAt')::timestamptz<=$1
      ORDER BY (data->>'nextRunAt')::timestamptz LIMIT 100`, [now.toISOString()]);
    return rows.rows.map(row => ({ ...row.data, teamId: row.team_id }));
  },
  get: id => getRecord("schedule", id),
  put: value => putRecord("schedule", value.id, value),
  withinTeam: withTeam,
};

export function nextScheduleTime(previous, intervalMinutes, now = new Date()) {
  const interval = intervalMinutes * 60_000;
  const elapsed = Math.max(0, now.getTime() - new Date(previous).getTime());
  return new Date(new Date(previous).getTime() + (Math.floor(elapsed / interval) + 1) * interval).toISOString();
}

export async function createSchedule(input) {
  const name = String(input?.name || "").trim();
  const testIds = input?.testIds;
  const intervalMinutes = Number(input?.intervalMinutes);
  if (!name || name.length > 120) throw invalid("Name the schedule in 120 characters or fewer.");
  if (!Array.isArray(testIds) || !testIds.length || testIds.length > 50 || new Set(testIds).size !== testIds.length || testIds.some(id => typeof id !== "string")) throw invalid("Select 1-50 distinct saved tests.");
  if (!Number.isInteger(intervalMinutes) || intervalMinutes < 15 || intervalMinutes > 10080) throw invalid("Choose an interval from 15 minutes to 7 days.");
  const testRevisions = {};
  for (const id of testIds) {
    const saved = await getRecord("test", id);
    if (!saved) throw invalid("A selected saved test no longer exists.");
    if (saved.generationStatus && saved.generationStatus !== "ready") throw invalid(`Review ${saved.name} before scheduling it.`);
    if (saved.plan?.prerequisites?.length || saved.plan?.variables?.length) throw invalid(`Supply prerequisites for ${saved.name} before scheduling it.`);
    testRevisions[id] = saved.revision;
  }
  const createdAt = new Date().toISOString();
  const schedule = { id: crypto.randomUUID(), name, testIds, testRevisions, intervalMinutes, enabled: true,
    createdAt, nextRunAt: new Date(Date.now() + intervalMinutes * 60_000).toISOString(), lastJobId: null, lastTriggeredAt: null };
  return putRecord("schedule", schedule.id, schedule);
}

export async function listSchedules() {
  const rows = await query(`SELECT s.data || jsonb_build_object('lastJobStatus',j.data->>'status') AS data
    FROM records s LEFT JOIN records j ON j.team_id=s.team_id AND j.kind='job' AND j.id=s.data->>'lastJobId'
    WHERE s.team_id=$1 AND s.kind='schedule' ORDER BY s.created_at DESC`, [teamId()]);
  return rows.rows.map(row => row.data);
}

export async function setScheduleEnabled(id, enabled) {
  if (typeof enabled !== "boolean") throw invalid("enabled must be true or false.");
  const schedule = await getRecord("schedule", id);
  if (!schedule) throw Object.assign(new Error("Schedule not found."), { statusCode: 404 });
  return putRecord("schedule", id, { ...schedule, enabled, nextRunAt: enabled ? new Date(Date.now() + schedule.intervalMinutes * 60_000).toISOString() : schedule.nextRunAt });
}

export async function removeSchedule(id) {
  if (!await deleteRecord("schedule", id)) throw Object.assign(new Error("Schedule not found."), { statusCode: 404 });
}

export async function tickSchedules({ now = new Date(), repository: store = repository, enqueue = enqueueJob, onError = error => console.error("Schedule trigger:", error.message) } = {}) {
  for (const due of await store.due(now)) {
    try {
      await store.withinTeam(due.teamId, async () => {
        const current = await store.get(due.id);
        if (!current?.enabled || current.nextRunAt !== due.nextRunAt || new Date(current.nextRunAt) > now) return;
        const job = await enqueue("suite", { testIds: current.testIds, testRevisions: current.testRevisions, reruns: 1 }, `schedule:${current.id}:${current.nextRunAt}`);
        await store.put({ ...current, lastJobId: job.id, lastTriggeredAt: now.toISOString(), nextRunAt: nextScheduleTime(current.nextRunAt, current.intervalMinutes, now) });
      });
    } catch (error) { onError(error); }
  }
}

export function startSchedules() {
  if (timer) return;
  const tick = () => tickSchedules().catch(error => console.error("Schedule tick:", error.message));
  timer = setInterval(tick, 60_000);
  timer.unref();
  tick();
}
export function stopSchedules() { if (timer) clearInterval(timer); timer = null; }
