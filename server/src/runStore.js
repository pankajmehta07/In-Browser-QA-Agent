import crypto from "node:crypto";
import { putRecord, listRecords, getRecord, query, teamId } from "./database.js";

export async function saveRun(run) {
    const savedRun = {
      id: crypto.randomUUID(),
      savedAt: new Date().toISOString(),
      ...summarizeRun(run),
      result: run,
    };
    savedRun.metrics = aggregateRunMetrics([savedRun]);
    return putRecord("run", savedRun.id, savedRun);
}

export async function getRunMetrics() {
  const keys = Object.keys(emptyRunMetrics());
  const result = await query(`SELECT ${keys.map(key => `COALESCE(SUM((data->'metrics'->>'${key}')::bigint),0) AS "${key}"`).join(",")}
    FROM records WHERE team_id=$1 AND kind='run'`, [teamId()]);
  const offset = await getRecord("legacy_metrics", "offset") || emptyRunMetrics();
  return Object.fromEntries(keys.map(key => [key, Number(result.rows[0][key]) + (offset[key] || 0)]));
}

export function aggregateRunMetrics(records) {
  const metrics = emptyRunMetrics();
  for (const record of records) {
    for (const execution of executionsIn(record.result || record)) {
      metrics.totalExecutions += 1;
      if (execution.status === "passed") metrics.passedExecutions += 1;
      else if (execution.status === "failed") metrics.failedExecutions += 1;
      else if (execution.status === "flaky") metrics.flakyExecutions += 1;
      if (execution.steps?.some((step) => step.wasHealed) || execution.wasHealed) metrics.healedExecutions += 1;
    }
  }
  return metrics;
}

function executionsIn(run) {
  if (run.type === "suite" && Array.isArray(run.tests)) {
    return run.tests.flatMap((test) => executionsIn(test.result || test));
  }
  if (Array.isArray(run.runs) && run.runs.length) return run.runs.flatMap(executionsIn);
  return [run];
}

function emptyRunMetrics() {
  return { totalExecutions: 0, passedExecutions: 0, failedExecutions: 0, flakyExecutions: 0, healedExecutions: 0 };
}

function addRunMetrics(left, right) {
  return Object.fromEntries(Object.keys(emptyRunMetrics()).map((key) => [key, left[key] + right[key]]));
}

export async function listRuns() {
  return listRecords("run", 1000);
}

function summarizeRun(run) {
  const executions = executionsIn(run);
  const steps = executions.flatMap((execution) => execution.steps || []);
  const healedSteps = steps.filter((step) => step.wasHealed);
  const totalCostUsd = steps.reduce(
    (total, step) => total + (step.estimatedCostUsd || 0),
    0,
  );

  return {
    status: run.status,
    flaky: Boolean(run.flaky),
    durationMs: run.durationMs,
    targetUrl: run.targetUrl || null,
    runCount: executions.length,
    healedCount: healedSteps.length,
    wasHealed: healedSteps.length > 0,
    totalCostUsd,
    rootCauseTitle: run.rootCause?.title || null,
    accessibilityIssueCount: run.accessibilityAudit?.issueCount || 0,
    accessibilityWarningCount: run.accessibilityAudit?.warningCount || 0,
  };
}
