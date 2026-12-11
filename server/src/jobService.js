import crypto from "node:crypto";
import { PgBoss } from "pg-boss";
import { databaseUrl } from "./config.js";
import { getRecord, putRecord, teamId, withTeam, query, deleteRecord, transaction } from "./database.js";
import { storeSecret, readSecret } from "./secretStore.js";
import { analyzeSite } from "./siteAnalyzer.js";
import { generateGoalWorkflow, generateWorkflows, inspectForWorkflow, summarizeScan, deterministicConclusion } from "./aiWorkflows.js";
import { executeScenario, executeSuite } from "./executionService.js";
import { saveTest } from "./testStore.js";
import { aiConfig } from "./aiService.js";
import { buildFindingRechecks } from "./recheckPlans.js";

let boss;
const controllers = new Map();
export async function startJobs() {
  boss = new PgBoss(databaseUrl);
  boss.on("error", error => console.error("Job queue:", error.message));
  await boss.start();
  await boss.createQueue("browserqa", { retryLimit: 0, expireInSeconds: 900 });
  await boss.work("browserqa", { localConcurrency: 1, batchSize: 1, pollingIntervalSeconds: 1 }, async jobs => {
    for (const item of jobs) {
      await withTeam(item.data.teamId, async () => {
        let record = await getRecord("job", item.data.recordId);
        if (!record || record.status !== "queued") return;
        const controller = new AbortController();
        controllers.set(record.id, controller);
        record = { ...record, status: "running", startedAt: new Date().toISOString() };
        await putRecord("job", record.id, record);
        try {
          const input = record.encryptedInput ? await readSecret(`job:${record.id}`) : record.input;
          const result = await performJob(record.kind, input, controller.signal);
          controller.signal.throwIfAborted();
          record = { ...record, status: "completed", result, finishedAt: new Date().toISOString() };
        } catch (error) {
          record = { ...record, status: controller.signal.aborted ? "cancelled" : "failed", errorMessage: error.message, finishedAt: new Date().toISOString() };
        } finally {
          controllers.delete(record.id);
          await putRecord("job", record.id, record);
          await deleteRecord("secret", `job:${record.id}`);
        }
      });
    }
  });
}
export async function enqueueJob(kind, input, requestKey) {
  if (!["scan", "workflow", "summary", "run", "suite"].includes(kind)) throw new Error("Unknown job kind.");
  const id = requestKey ? crypto.createHash("sha256").update(`${teamId()}|${kind}|${requestKey}`).digest("hex") : crypto.randomUUID();
  return transaction(async client => {
    await client.query("SELECT pg_advisory_xact_lock(hashtext($1))", [`${teamId()}:${id}`]);
    const existing = await getRecord("job", id);
    if (existing) return existing;
    if (input.testId) {
      const test = await getRecord("test", input.testId);
      if (!test) throw new Error("Saved test not found.");
      input = { ...input, testRevision: test.revision };
    }
    await storeSecret(`job:${id}`, input, client);
    const record = { id, kind, encryptedInput: true, status: "queued", createdAt: new Date().toISOString() };
    await putRecord("job", id, record, client);
    const queueId = await boss.send("browserqa", { recordId: id, teamId: teamId() }, { singletonKey: `${teamId()}:${id}`, retryLimit: 0, db: { executeSql: (sql, values) => client.query(sql, values) } });
    await putRecord("job", id, { ...record, queueId }, client);
    return record;
  });
}
export async function cancelJob(id) {
  const record = await getRecord("job", id);
  if (!record) throw new Error("Job not found.");
  if (["completed", "failed", "cancelled"].includes(record.status)) return record;
  controllers.get(id)?.abort();
  if (record.queueId) await boss.cancel("browserqa", record.queueId);
  await deleteRecord("secret", `job:${record.id}`);
  return putRecord("job", id, { ...record, status: "cancelled" });
}
export async function getJob(id) {
  const record = await getRecord("job", id);
  if (record && ["queued", "running"].includes(record.status) && record.queueId) {
    const queued = await boss.getJobById("browserqa", record.queueId);
    if (!queued || ["failed", "cancelled", "completed"].includes(queued.state)) {
      const latest = await getRecord("job", id);
      if (["queued", "running"].includes(latest.status)) {
        return putRecord("job", id, { ...latest, status: "interrupted", errorMessage: "The worker stopped before recording a result. Review target state before running again." });
      }
      return latest;
    }
  }
  return record;
}
export async function performJob(kind, input, signal) {
  if (kind === "run") return executeScenario(input, { signal });
  if (kind === "suite") return executeSuite(input, { signal });
  if (kind === "summary") {
    const report = await getRecord("scan", input.scanId);
    if (!report) throw new Error("Scan not found.");
    report.conclusion = await summarizeScan(report);
    await putRecord("scan", report.scan.id, report);
    return report;
  }
  if (kind === "workflow") {
    const scan = input.scanId ? await getRecord("scan", input.scanId) : null;
    const inventory = scan?.inventory || await inspectForWorkflow(input.targetUrl, input);
    const result = input.goal?.trim() && !scan
      ? await generateGoalWorkflow({ goal: input.goal, targetUrl: input.targetUrl, inventory })
      : await generateWorkflows({ goal: input.goal, inventory, scanId: input.scanId });
    const tests = [];
    for (const plan of result.workflows) {
      signal?.throwIfAborted();
      tests.push(await saveTest({ name: plan.name, instruction: plan.instruction, plan, targetUrl: scan?.targetUrl || input.targetUrl, category: plan.category,
        generationStatus: plan.status, sourceScanId: input.scanId, variant: "original", reruns: 1 }));
    }
    return { ...result, tests };
  }
  const report = await analyzeSite(input.targetUrl, { ...input, signal });
  report.conclusion = deterministicConclusion(report);
  const rechecks = buildFindingRechecks(report);
  report.recheckTestIds = [];
  report.recheckNotes = rechecks.skipped;
  for (const candidate of rechecks.tests) {
    signal?.throwIfAborted();
    const saved = await saveTest(candidate);
    report.recheckTestIds.push(saved.id);
  }
  await putRecord("scan", report.scan.id, report);
  if (input.generateAi !== false && aiConfig().apiKey) {
    try { report.conclusion = await summarizeScan(report); }
    catch (error) { report.aiNotice = error.message; }
    signal?.throwIfAborted();
    try {
      const result = await generateWorkflows({ inventory: report.inventory, scanId: report.scan.id });
      report.generatedTestIds = [];
      for (const plan of result.workflows) {
        const saved = await saveTest({ name: plan.name, instruction: plan.instruction, plan, targetUrl: report.targetUrl, category: plan.category,
          generationStatus: plan.status, sourceScanId: report.scan.id, variant: "original", reruns: 1 });
        report.generatedTestIds.push(saved.id);
      }
    } catch (error) { report.aiNotice = [report.aiNotice, error.message].filter(Boolean).join(" "); }
  } else report.aiNotice = "AI is not configured. Measured findings and regression rechecks are available.";
  await putRecord("scan", report.scan.id, report);
  return report;
}
export async function stopJobs() {
  for (const controller of controllers.values()) controller.abort();
  if (boss) await boss.stop({ graceful: true, timeout: 5000 });
}
