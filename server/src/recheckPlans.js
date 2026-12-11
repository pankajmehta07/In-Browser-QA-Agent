import { isSupportedFindingRule } from "./analysisReport.js";
import { renderSteps } from "./workflowPlan.js";

export function buildFindingRechecks(report) {
  const tests = [];
  const skipped = [];
  const seen = new Set();
  for (const issue of report.issues || []) {
    const key = `${issue.url}|${issue.rule}`;
    if (!isSupportedFindingRule(issue.rule) || !issue.url || !issue.location) {
      skipped.push({ findingId: issue.id, reason: "This finding needs a site-specific test." });
      continue;
    }
    if (seen.has(key)) continue;
    seen.add(key);
    const steps = [{ action: "check_finding", rule: issue.rule, location: issue.location }];
    const instruction = renderSteps(steps);
    tests.push({ name: `Recheck ${issue.title} on ${issue.location}`.slice(0, 160),
      instruction, targetUrl: issue.url, category: issue.categoryLabel || issue.category || "Regression",
      generationStatus: "ready", requirementId: issue.fingerprint || issue.id,
      sourceScanId: report.scan.id, findingIds: [issue.id], variant: "original", reruns: 1,
      plan: { version: 1, steps, instruction, variables: [], prerequisites: [], status: "ready" } });
  }
  return { tests, skipped };
}
