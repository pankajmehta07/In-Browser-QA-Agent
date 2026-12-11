import { runStructuredTest } from "./runner.js";
import { parseInstructionWithFallback } from "./instructionParser.js";
import { explainFailure } from "./rootCause.js";
import { auditAccessibility } from "./accessibilityAudit.js";
import { getRecord } from "./database.js";
import { saveRun } from "./runStore.js";
import { listTests, listTestRevisions } from "./testStore.js";
import { bindVariables } from "./workflowPlan.js";
import { normalizeTargetUrl } from "./targetUrl.js";

export async function executeScenario(input, { signal } = {}) {
  const test = input.testId ? input.testRevision
    ? (await listTestRevisions(input.testId)).find(item => item.revision === input.testRevision)
    : await getRecord("test", input.testId) : null;
  if (input.testId && !test) throw new Error("Saved test not found.");
  const instruction = input.instruction ?? test?.instruction;
  if (typeof instruction !== "string" || !instruction.trim()) throw new Error("Enter test instructions.");
  const targetUrl = normalizeTargetUrl(test?.targetUrl || input.targetUrl);
  const usePlan = test?.plan && instruction === test.instruction;
  if (usePlan && test.plan.prerequisites?.length) throw new Error(`This workflow needs input: ${test.plan.prerequisites.join(" ")}`);
  const parsed = usePlan ? { steps: test.plan.steps, metadata: { source: "saved_plan", revision: test.revision } } : await parseInstructionWithFallback(instruction, { targetUrl, useSavedSession: Boolean(input.useSavedSession) });
  const generatedSteps = bindVariables(parsed.steps, input.variables || {});
  const runCount = Math.max(1, Math.min(Number(input.reruns ?? test?.reruns) || 1, 5));
  const runs = [];
  for (let i = 0; i < runCount; i++) {
    signal?.throwIfAborted();
    const result = await runStructuredTest(generatedSteps, { targetUrl, variant: input.variant || test?.variant || "original",
      useSavedSession: Boolean(input.useSavedSession), visualTestId: test?.visual ? test.id : undefined, signal });
    runs.push({ ...result, targetUrl, parser: parsed.metadata, rootCause: explainFailure(result), accessibilityAudit: auditAccessibility(result.accessibility?.final || []),
      testId: test?.id, testRevision: test?.revision, runNumber: i + 1 });
  }
  const statuses = new Set(runs.map(run => run.status));
  const result = { ...runs.at(-1), ...(runs.length > 1 ? { runs, status: statuses.size > 1 ? "flaky" : runs[0].status, flaky: statuses.size > 1 } : {}) };
  const saved = await saveRun(result);
  return { ...result, savedRunId: saved.id };
}

export async function executeSuite(input, options = {}) {
  const tests = await listTests();
  const selected = input.testIds?.length ? input.testIds.map(id => tests.find(test => test.id === id) || { id, name: "Removed test", missing: true }) : tests;
  if (!selected.length) throw new Error("No saved tests selected.");
  const results = [];
  for (const test of selected) {
    options.signal?.throwIfAborted();
    const revision = input.testRevisions?.[test.id];
    const pinned = revision ? (await listTestRevisions(test.id)).find(item => item.revision === revision) : test;
    if (test.missing || !pinned) {
      results.push({ id: test.id, name: test.name, status: "blocked", errorMessage: "The scheduled test revision is no longer available." });
      continue;
    }
    if (pinned.plan?.prerequisites?.length || (pinned.plan?.variables || []).some(name => !input.variables?.[name])) {
      results.push({ id: test.id, name: test.name, status: "blocked", errorMessage: "Supply the workflow prerequisites and variables." });
      continue;
    }
    const result = await executeScenario({ ...input, testId: test.id, testRevision: revision }, options);
    results.push({ id: test.id, name: test.name, status: result.status, durationMs: result.durationMs, result });
  }
  return { type: "suite", tests: results, testCount: results.length, passedCount: results.filter(item => item.status === "passed").length,
    failedCount: results.filter(item => item.status === "failed").length, flakyCount: results.filter(item => item.status === "flaky").length,
    blockedCount: results.filter(item => item.status === "blocked").length,
    status: results.every(item => item.status === "passed") ? "passed" : results.some(item => item.status === "failed") ? "failed" : "blocked" };
}
