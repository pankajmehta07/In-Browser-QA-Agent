import { apiRequest, jsonRequest } from "./api.js";

export const terminalJob = job => ["completed", "failed", "cancelled", "interrupted"].includes(job?.status);
export const dataRequest = (path, options) => apiRequest(`/compat${path}`, options);

export function definitionBody(form) {
  if (!form.name.trim() || !form.instruction.trim()) throw new Error("Enter a test name and instructions.");
  const configuration = JSON.parse(form.configuration);
  if (!configuration || Array.isArray(configuration) || typeof configuration !== "object") throw new Error("Configuration must be a JSON object.");
  const plan = form.plan.trim() ? JSON.parse(form.plan) : null;
  if (plan && (!Array.isArray(plan.steps) || !plan.steps.length)) throw new Error("Add at least one test step.");
  return { name: form.name.trim(), instruction: form.instruction, variant: form.variant,
    reruns: Number(form.reruns), plan, configuration };
}

export function executionRequest(tests) {
  if (!tests.length || tests.length > 10) throw new Error("Select between 1 and 10 reviewed tests.");
  if (tests.some(test => !test.plan || !Number.isInteger(test.revision))) throw new Error("Every selected test needs a saved plan and revision. Edit it in Test Runner first.");
  return { kind: tests.length === 1 ? "run" : "suite", confirm_execution: true,
    tests: tests.map(test => ({ test_id: test.id, revision: test.revision })) };
}

export function submitJob(body, key) {
  const options = jsonRequest("POST", body);
  options.headers["Idempotency-Key"] = key;
  return apiRequest("/jobs", options);
}

export async function deleteSelection(ids, request = dataRequest) {
  const deleted = [], failed = [];
  for (const id of ids) {
    try { await request(`/tests/${encodeURIComponent(id)}`, { method: "DELETE" }); deleted.push(id); }
    catch (error) { failed.push({ id, message: error.message }); }
  }
  return { deleted, failed };
}
