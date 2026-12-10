import test from "node:test";
import assert from "node:assert/strict";
import { generateGoalWorkflow, parseWithAi, selectWorkflowEvidence } from "../src/aiWorkflows.js";
import { validateSteps } from "../src/actionSchema.js";
import { parseInstruction } from "../src/parser.js";
import { renderSteps, validateWorkflow, bindVariables } from "../src/workflowPlan.js";
import { createAiService } from "../src/aiService.js";

const inventory = [{ url: "https://example.com/courses", title: "Courses", controls: [
  { id: "search", role: "textbox", name: "Search courses", tag: "input" },
  { id: "submit", role: "button", name: "Search", tag: "button" },
] }];

test("explicit URL actions round trip without turning URLs into visible labels", () => {
  const steps = validateSteps([{ action: "navigate", target: "https://example.com/courses" }, { action: "check_url", value: "/courses" }]);
  assert.deepEqual(parseInstruction(renderSteps(steps)), steps);
});

test("generated workflows reject invented page controls", () => {
  assert.throws(() => validateWorkflow({ name: "Login", steps: [{ action: "click", target: "Login", targetRef: "invented" }], prerequisites: [] }, inventory), /observed|unknown/i);
});

test("generated workflows preserve grounded targets and missing input state", () => {
  const plan = validateWorkflow({ name: "Find course", category: "Search", steps: [
    { action: "type", target: "Search courses", targetRef: "search", value: "{{query}}" },
    { action: "click", target: "Search", targetRef: "submit" },
    { action: "check_url", value: "/courses" },
  ], prerequisites: [] }, inventory);
  assert.equal(plan.status, "needs_input");
  assert.deepEqual(plan.variables, ["query"]);
  assert.throws(() => bindVariables(plan.steps, {}), /query/);
  assert.equal(bindVariables(plan.steps, { query: "Engineering" })[0].value, "Engineering");
});

test("a user-described workflow can continue through controls revealed after login", async () => {
  const goal = "Log in, then create a project named Neve and confirm it appears.";
  const steps = [
    { action: "type", target: "Email", value: "user@example.com" },
    { action: "type", target: "Password", value: "password123" },
    { action: "click", target: "Login" },
    { action: "goto", target: "Projects" },
    { action: "click", target: "Create Project" },
    { action: "type", target: "Project Name", value: "Neve" },
    { action: "click", target: "Create Project" },
    { action: "check_visible", target: "Neve" },
  ];
  const service = { generate: async request => ({ value: request.validate({ steps }), metadata: { model: "test" } }) };
  const result = await generateGoalWorkflow({ goal, targetUrl: "http://127.0.0.1:5173/", inventory: [{
    url: "http://127.0.0.1:5173/", title: "Login", controls: [
      { id: "email", role: "textbox", name: "Email" },
      { id: "password", role: "textbox", name: "Password" },
      { id: "login", role: "button", name: "Login" },
    ],
  }], service });
  assert.equal(result.workflows[0].version, 1);
  assert.equal(result.workflows[0].status, "ready");
  assert.deepEqual(parseInstruction(result.workflows[0].instruction), steps);
  assert.equal(result.workflows[0].steps[3].target, "Projects");
});

test("AI output is cached only after validation and invalid output is bounded", async () => {
  let calls = 0;
  const service = createAiService({
    config: { apiKey: "test", baseUrl: "https://api.groq.com/openai/v1", dailyBudget: 10000, scanBudget: 10000 },
    repository: memoryRepository(),
    fetchImpl: async () => {
      calls += 1;
      return new Response(JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: '{"answer":"ready"}' } }], usage: { prompt_tokens: 20, completion_tokens: 10 } }), { status: 200 });
    },
  });
  const options = { task: "summary", model: "test", input: { site: "example.com" }, schema: { type: "object", properties: { answer: { type: "string" } }, required: ["answer"], additionalProperties: false }, validate: value => value };
  assert.equal((await service.generate(options)).value.answer, "ready");
  assert.equal((await service.generate(options)).metadata.cacheHit, true);
  assert.equal(calls, 1);
});

test("AI output is not cached when usage settlement fails", async () => {
  let cached = false;
  const repository = memoryRepository();
  repository.setCache = async () => { cached = true; };
  repository.settle = async () => { throw new Error("usage settlement failed"); };
  const service = createAiService({
    config: { apiKey: "test", baseUrl: "https://api.groq.com/openai/v1", dailyBudget: 10000, scanBudget: 10000 },
    repository,
    fetchImpl: async () => new Response(JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: '{"ok":true}' } }], usage: { prompt_tokens: 2, completion_tokens: 1 } }), { status: 200 }),
  });
  const schema = { type: "object", properties: { ok: { type: "boolean" } }, required: ["ok"], additionalProperties: false };
  await assert.rejects(service.generate({ task: "connection", model: "test", input: {}, schema }), /usage settlement failed/);
  assert.equal(cached, false);
});

test("natural-language credentials are hidden from the LLM and restored in steps", async () => {
  const instruction = "Check login flow using Email: user@example.com and password: password123 . Create New Project named Rudra.";
  let sent;
  const result = await parseWithAi(instruction, { service: { generate: async request => {
    sent = request.input.instruction;
    return { value: [{ action: "type", target: "Email", value: "{{private_0}}" }, { action: "type", target: "Password", value: "{{private_1}}" }], metadata: { model: "test" } };
  } } });
  assert.doesNotMatch(sent, /user@example\.com|password123/);
  assert.equal(result.steps[0].value, "user@example.com");
  assert.equal(result.steps[1].value, "password123");
});

test("natural-language parsing supplies observed controls and rejects invented starting navigation", async () => {
  let sent;
  const service = { generate: async request => {
    sent = request.input;
    return { value: request.validate({ steps: [{ action: "goto", target: "Login page URL" }] }), metadata: { model: "test" } };
  } };
  await assert.rejects(parseWithAi("Log in", { service, inventory: [{ url: "https://example.com/", title: "Login", controls: [
    { role: "heading", name: "Login" }, { role: "textbox", name: "Email" }, { role: "button", name: "Login" },
  ] }] }), /not visible|invented/i);
  assert.equal(sent.pages[0].controls[0].name, "Login");
});

test("natural-language parsing requires a login submit and a real assertion", async () => {
  const inventory = [{ url: "https://example.com/", controls: [
    { role: "textbox", name: "Email" }, { role: "textbox", name: "Password" },
    { role: "button", name: "Show" }, { role: "button", name: "Login" },
  ] }];
  const service = { generate: async request => ({ value: request.validate({ steps: [
    { action: "type", target: "Email", value: "{{private_0}}" },
    { action: "type", target: "Password", value: "{{private_1}}" },
    { action: "click", target: "Show" },
    { action: "check", target: "Project named Rudra appears" },
  ] }), metadata: {} }) };
  await assert.rejects(parseWithAi("Check login flow using Email: user@example.com and password: password123. Create project named Rudra.", { inventory, service }), /login|submit|checkbox/i);
});

test("creation requests cannot become unrelated password visibility clicks", async () => {
  const service = { generate: async request => ({ value: request.validate({ steps: [
    { action: "type", target: "Email", value: "{{private_0}}" },
    { action: "type", target: "Password", value: "{{private_1}}" },
    { action: "click", target: "Login" },
    { action: "click", target: "Show" },
    { action: "check_visible", target: "Rudra" },
  ] }), metadata: {} }) };
  await assert.rejects(parseWithAi("Check login flow using Email: user@example.com and password: password123. Create New Project named Rudra.", {
    service, inventory: [{ url: "https://example.com/", controls: [{ role: "textbox", name: "Email" }, { role: "textbox", name: "Password" }, { role: "button", name: "Login" }, { role: "button", name: "Show" }] }],
  }), /create|Rudra|Show/i);
});

test("demo project creation navigates to Projects after login before opening the form", async () => {
  const instruction = "Check login flow using Email: user@example.com and password: password123. Create New Project named Rudra.";
  const inventory = [{ url: "http://127.0.0.1:5173/", controls: [
    { role: "textbox", name: "Email" }, { role: "textbox", name: "Password" }, { role: "button", name: "Login" },
  ] }];
  const steps = [
    { action: "type", target: "Email", value: "{{private_0}}" },
    { action: "type", target: "Password", value: "{{private_1}}" },
    { action: "click", target: "Login" },
    { action: "click", target: "Create Project" },
    { action: "type", target: "Project Name", value: "Rudra" },
    { action: "click", target: "Create Project" },
    { action: "check_visible", target: "Rudra" },
  ];
  const service = { generate: async request => ({ value: request.validate({ steps }), metadata: {} }) };
  await assert.rejects(parseWithAi(instruction, { service, inventory, targetUrl: "http://127.0.0.1:5173/" }), /Projects.*before/i);
  steps.splice(3, 0, { action: "goto", target: "Projects" });
  const result = await parseWithAi(instruction, { service, inventory, targetUrl: "http://127.0.0.1:5173/" });
  assert.deepEqual(result.steps.slice(2, 5).map(step => [step.action, step.target]), [
    ["click", "Login"], ["goto", "Projects"], ["click", "Create Project"],
  ]);
});

test("demo project creation rejects a guessed generic submit control", async () => {
  const steps = [
    { action: "type", target: "Email", value: "user@example.com" },
    { action: "type", target: "Password", value: "password123" },
    { action: "click", target: "Login" },
    { action: "click", target: "Projects" },
    { action: "click", target: "Create Project" },
    { action: "type", target: "Project Name", value: "Neve" },
    { action: "click", target: "Submit" },
    { action: "check_visible", target: "Neve" },
  ];
  const service = { generate: async request => ({ value: request.validate({ steps }), metadata: {} }) };
  await assert.rejects(parseWithAi("Log in and create a project named Neve.", {
    service, targetUrl: "http://127.0.0.1:5173/", inventory: [{ url: "http://127.0.0.1:5173/", controls: [
      { role: "button", name: "Login" }, { role: "textbox", name: "Email" }, { role: "textbox", name: "Password" },
    ] }],
  }), /Create Project.*submit/i);
});

test("a provider schema-generation error gets one corrected retry", async () => {
  let calls = 0;
  const service = createAiService({
    config: { apiKey: "test", baseUrl: "https://example.com", dailyBudget: 10000, scanBudget: 10000 },
    repository: memoryRepository(),
    fetchImpl: async (_url, options) => {
      calls += 1;
      const body = JSON.parse(options.body);
      assert.match(body.messages[0].content, /visible control names/i);
      if (calls === 1) return new Response(JSON.stringify({ error: { code: "json_validate_failed", message: "Generated JSON does not match the expected schema." } }), { status: 400 });
      assert.match(body.messages.at(-1).content, /steps/i);
      return new Response(JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: '{"steps":[]}' } }], usage: { prompt_tokens: 20, completion_tokens: 10 } }), { status: 200 });
    },
  });
  const schema = { type: "object", properties: { steps: { type: "array", items: { type: "object" } } }, required: ["steps"], additionalProperties: false };
  assert.deepEqual((await service.generate({ task: "parse", model: "test", input: { instruction: "Log in" }, schema })).value, { steps: [] });
  assert.equal(calls, 2);
});

test("cached responses are revalidated before transforming into executable plans", async () => {
  const service = createAiService({ config: { apiKey: "test" }, repository: memoryRepository(),
    fetchImpl: async () => new Response(JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: '{"steps":["click"]}' } }] })) });
  const options = { task: "parse", model: "test", input: {}, schema: { type: "object" },
    validate: value => value.steps.map(action => ({ action })) };
  assert.deepEqual((await service.generate(options)).value, [{ action: "click" }]);
  assert.deepEqual((await service.generate(options)).value, [{ action: "click" }]);
});

test("AI rejects a conclusion referencing findings absent from the scan", async () => {
  const service = createAiService({
    config: { apiKey: "test", dailyBudget: 10000, scanBudget: 10000 },
    repository: memoryRepository(),
    fetchImpl: async () => new Response(JSON.stringify({ choices: [{ finish_reason: "stop", message: { content: '{"findingId":"invented"}' } }], usage: { prompt_tokens: 10, completion_tokens: 10 } }), { status: 200 }),
  });
  await assert.rejects(service.generate({ task: "summary", model: "test", input: {}, schema: { type: "object" }, validate: value => { if (value.findingId !== "real") throw new Error("Unknown finding"); return value; } }), /Unknown finding/);
});

test("AI refuses work before dispatch when its daily budget is exhausted", async () => {
  let dispatched = false;
  const repository = memoryRepository();
  repository.reserve = async () => { throw new Error("Daily token budget reached"); };
  const service = createAiService({ config: { apiKey: "test" }, repository, fetchImpl: async () => { dispatched = true; } });
  await assert.rejects(service.generate({ task: "summary", model: "test", input: {}, schema: { type: "object" } }), /budget/);
  assert.equal(dispatched, false);
});

function memoryRepository() {
  const cache = new Map();
  return { getCache: async key => cache.get(key), setCache: async (key, value) => cache.set(key, value), reserve: async () => "reservation", settle: async () => {} };
}

test("workflow evidence stays within budget and prioritizes controls matching the goal", () => {
  const inventory = [{ url: "https://example.com/", title: "Courses", controls: Array.from({ length: 200 }, (_, i) => ({ id: String(i), role: "button", name: i === 199 ? "Search courses" : `Navigation control ${i}` })) }];
  const selected = selectWorkflowEvidence(inventory, "Search courses");
  assert.ok(JSON.stringify(selected).length < 6000);
  assert.equal(selected[0].controls[0].name, "Search courses");
});
