import assert from "node:assert/strict";
import test from "node:test";

import { parseInstructionWithFallback } from "../src/instructionParser.js";

test("uses the deterministic parser before contacting the SLM", async () => {
  let modelWasCalled = false;
  const result = await parseInstructionWithFallback("Click Login.", {
    environment: { SLM_ENABLED: "true" },
    fetchImpl: async () => {
      modelWasCalled = true;
    },
  });

  assert.equal(modelWasCalled, false);
  assert.deepEqual(result.steps, [{ action: "click", target: "Login" }]);
  assert.equal(result.metadata.source, "rule_based");
});

test("falls back to the SLM for natural-language variations", async () => {
  const result = await parseInstructionWithFallback(
    "Navigate to the users section and open the add-user form.",
    {
      environment: { SLM_ENABLED: "true" },
      fetchImpl: async () => ({
        ok: true,
        status: 200,
        async json() {
          return {
            message: {
              content: JSON.stringify([
                { action: "goto", target: "Users" },
                { action: "click", target: "Add User" },
              ]),
            },
          };
        },
      }),
    },
  );

  assert.deepEqual(result.steps, [
    { action: "goto", target: "Users" },
    { action: "click", target: "Add User" },
  ]);
  assert.match(result.metadata.fallbackReason, /Unsupported instruction line/);
  assert.equal(result.metadata.source, "slm");
  assert.equal(result.metadata.model, "qwen2.5-coder:1.5b");
});

test("preserves the rule-parser error when the SLM fallback is disabled", async () => {
  await assert.rejects(
    () =>
      parseInstructionWithFallback("Make the application perfect.", {
        environment: { SLM_ENABLED: "false" },
      }),
    /Unsupported instruction line/,
  );
});
