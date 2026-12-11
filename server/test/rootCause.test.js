import assert from "node:assert/strict";
import test from "node:test";
import { explainFailure } from "../src/rootCause.js";

const checkName = 'Check that accessibility issue "Certain ARIA roles must contain particular children" is absent';

test("explains a remaining accessibility violation instead of a text mismatch", () => {
  const explanation = explainFailure({
    status: "failed",
    steps: [{ name: checkName, status: "failed", errorMessage: "1 affected element(s) remain: Certain ARIA roles must contain particular children" }],
  });

  assert.equal(explanation.title, "Accessibility issue remains");
  assert.match(explanation.summary, /recheck completed, but the issue is still present/);
  assert.match(explanation.likelyCause, /ARIA/i);
  assert.match(explanation.recommendation, /affected element/i);
});

test("distinguishes an audit tool error from a site violation", () => {
  const explanation = explainFailure({
    status: "failed",
    steps: [{ name: checkName, status: "failed", errorMessage: "Please use browser.newContext()" }],
  });

  assert.equal(explanation.title, "Accessibility audit could not complete");
  assert.match(explanation.likelyCause, /browser.newContext/);
});

test("a rechecked finding reports its page, evidence, fix, and expected result", () => {
  const explanation = explainFailure({
    status: "failed",
    steps: [{
      name: "Check that every image has alternative text",
      status: "failed",
      errorMessage: "1 matching finding(s) remain",
      finding: {
        rule: "axe:image-alt",
        title: "Images must have alternative text",
        url: "https://example.com/e-resources",
        observed: "1 element(s) fail image-alt.",
        evidence: 'img[decoding="async"]',
        recommendation: "Add meaningful alt text to the image.",
        expected: "Images have appropriate alternative text.",
      },
    }],
  });
  assert.equal(explanation.title, "Finding still present");
  assert.match(explanation.summary, /\/e-resources/);
  assert.match(explanation.evidence, /img\[decoding/);
  assert.match(explanation.recommendation, /meaningful alt text/);
  assert.match(explanation.expectedResult, /alternative text/);
});
