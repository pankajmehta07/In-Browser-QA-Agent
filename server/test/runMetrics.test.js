import assert from "node:assert/strict";
import test from "node:test";
import { aggregateRunMetrics } from "../src/runStore.js";

test("counts individual executions across reruns and suites", () => {
  const records = [
    { result: { status: "passed", steps: [{ wasHealed: true }] } },
    { result: { status: "flaky", runs: [
      { status: "passed", steps: [] },
      { status: "failed", steps: [{ wasHealed: true }] },
    ] } },
    { result: { type: "suite", tests: [
      { result: { status: "passed", steps: [] } },
      { result: { status: "failed", steps: [] } },
    ] } },
  ];

  assert.deepEqual(aggregateRunMetrics(records), {
    totalExecutions: 5,
    passedExecutions: 3,
    failedExecutions: 2,
    flakyExecutions: 0,
    healedExecutions: 2,
  });
});
