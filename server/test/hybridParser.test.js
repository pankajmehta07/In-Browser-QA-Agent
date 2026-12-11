import test from "node:test";
import assert from "node:assert/strict";
import { parseInstructionWithFallback } from "../src/instructionParser.js";

test("hybrid parser sends only unrecognized lines and preserves known actions in order", async () => {
  const calls = [];
  const result = await parseInstructionWithFallback("Type secret123 into Password.\nPress the Continue button.\nCheck that Dashboard is visible.", {
    environment: { LLM_PROVIDER: "groq" },
    parseAi: async instruction => {
      calls.push(instruction);
      return { steps: [{ action: "click", target: "Continue" }], metadata: { source: "llm", inputTokens: 10 } };
    },
  });
  assert.deepEqual(calls, ["Press the Continue button."]);
  assert.deepEqual(result.steps.map(step => step.action), ["type", "click", "check_visible"]);
  assert.equal(result.steps[0].value, "secret123");
});

test("a prose login-and-project request goes to the LLM as one workflow", async () => {
  const instruction = "Check login flow using Email: user@example.com and password: password123 . Create New Project named Rudra.";
  const calls = [];
  const result = await parseInstructionWithFallback(instruction, {
    environment: { LLM_PROVIDER: "groq" },
    parseAi: async text => {
      calls.push(text);
      return { steps: [
        { action: "type", target: "Email", value: "user@example.com" },
        { action: "type", target: "Password", value: "password123" },
        { action: "click", target: "Login" },
        { action: "goto", target: "Projects" },
        { action: "click", target: "Create Project" },
        { action: "type", target: "Project Name", value: "Rudra" },
        { action: "click", target: "Create Project" },
      ], metadata: { model: "test-model", inputTokens: 20, outputTokens: 30 } };
    },
  });
  assert.deepEqual(calls, [instruction]);
  assert.equal(result.metadata.source, "llm");
  assert.deepEqual(result.steps.map(step => step.action), ["type", "type", "click", "goto", "click", "type", "click"]);
});
