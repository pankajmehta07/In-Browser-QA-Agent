import test from "node:test";
import assert from "node:assert/strict";
import { explainFailedRun } from "../src/failureExplanation.js";

test("failure explanation sends bounded diagnostic facts without raw logs or secrets", async () => {
  let request;
  const run = { status: "failed", targetUrl: "https://example.com/login?token=private",
    errorMessage: "Timeout after password=hunter2 for person@example.com",
    steps: [{ name: "Click Login", status: "failed", errorMessage: "person@example.com secret" }],
    rootCause: { title: "Step execution failed" } };
  const result = await explainFailedRun(run, { generate: async options => {
    request = options;
    return { value: { whatHappened: "Login did not complete.", possibleCause: "The button may not be reachable.", nextCheck: "Inspect the login form.", suggestedFix: "Verify its button and loading state." }, metadata: { model: "stub" } };
  } });
  assert.equal(result.source, "llm");
  assert.equal(request.task, "explain");
  assert.equal(request.input.page, "https://example.com/login");
  assert.equal(request.input.failedStep, "Click Login");
  assert.doesNotMatch(JSON.stringify(request.input), /hunter2|private|person@example.com/);
});

test("only a failed execution can be explained", async () => {
  await assert.rejects(explainFailedRun({ status: "passed" }, { generate: () => { throw new Error("Should not call AI"); } }), /failed run/i);
});
