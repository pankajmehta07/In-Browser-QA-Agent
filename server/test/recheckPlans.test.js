import test from "node:test";
import assert from "node:assert/strict";
import { buildFindingRechecks } from "../src/recheckPlans.js";

test("finding rechecks target the affected page and supported rule", () => {
  const report = { targetUrl: "https://example.com", scan: { id: "scan-1" }, issues: [
    { id: "finding-1", rule: "axe:image-alt", location: "/resources", url: "https://example.com/resources", title: "Images need alt text", categoryLabel: "Accessibility", severity: "Major" },
    { id: "finding-2", rule: "unsupported_new_rule", location: "/", url: "https://example.com/", title: "Unknown", categoryLabel: "Other", severity: "Minor" },
  ] };
  const { tests, skipped } = buildFindingRechecks(report);
  assert.equal(tests.length, 1);
  assert.equal(skipped.length, 1);
  assert.equal(tests[0].targetUrl, "https://example.com/resources");
  assert.deepEqual(tests[0].plan.steps, [{ action: "check_finding", rule: "axe:image-alt", location: "/resources" }]);
});

test("unlisted axe rules still produce runnable rechecks", () => {
  const report = { scan: { id: "scan-2" }, issues: [
    { id: "finding-3", rule: "axe:landmark-one-main", location: "/resources", url: "https://example.com/resources", title: "Page needs one main landmark", categoryLabel: "Accessibility" },
  ] };
  const { tests, skipped } = buildFindingRechecks(report);
  assert.equal(skipped.length, 0);
  assert.equal(tests.length, 1);
  assert.equal(tests[0].instruction, "Check that finding axe:landmark-one-main on /resources is resolved.");
  assert.deepEqual(tests[0].plan.steps, [{ action: "check_finding", rule: "axe:landmark-one-main", location: "/resources" }]);
});
