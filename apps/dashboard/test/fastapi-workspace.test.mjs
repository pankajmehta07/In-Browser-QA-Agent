import assert from "node:assert/strict";
import { before, after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { mkdir } from "node:fs/promises";
import { createServer } from "vite";
import { chromium, expect } from "@playwright/test";
import { blockForeignRequests } from "./browser-fixture.mjs";

let server, browser, url;
const id = "11111111-1111-4111-8111-111111111111";
const jobId = "22222222-2222-4222-8222-222222222222";
const plan = { schema_version: 2, setup: [], steps: [{ action: "check_visible", target: "Projects" }], cleanup: [] };
async function capture(page, name) {
  if (process.env.BROWSERQA_CAPTURE_UI !== "1") return;
  const directory = fileURLToPath(new URL("../../../output/playwright/", import.meta.url));
  await mkdir(directory, { recursive: true });
  if (!name.includes("mobile")) await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: `${directory}/${name}.png`, fullPage: false });
}
before(async () => {
  server = await createServer({ configFile: false, root: fileURLToPath(new URL("../", import.meta.url)),
    define: { "import.meta.env.VITE_DASHBOARD_BACKEND": JSON.stringify("fastapi") },
    logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
  await server.listen();
  url = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await server?.close(); });

async function workspace(t, overrides = {}) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: "reduce" }); t.after(() => context.close());
  const page = await context.newPage(); page.setDefaultTimeout(3500);
  await blockForeignRequests(page, new URL(url).origin);
  page.on("pageerror", error => console.error("Workspace browser error:", error.message));
  const state = { writes: [], tests: [{ id, name: "Projects smoke", instruction: "Review Projects", revision: 3,
    variant: "original", reruns: 1, plan, configuration: { category: "Regression", source_metadata: { origin: "review" } } }],
    job: null, ...overrides };
  await page.route("**/api/**", async route => {
    const request = route.request(), path = new URL(request.url()).pathname.replace("/api", "");
    const method = request.method();
    const json = (data, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(data) });
    if (method !== "GET") state.writes.push({ path, method, body: request.postDataJSON(), key: request.headers()["idempotency-key"] });
    if (path === "/compat/health") return json({ ok: true });
    if (path === '/schedules/configuration') return json({ enabled: !!state.scheduling, target: 'https://staging.example/' });
    if (path === '/imports/configuration') return json({ enabled: !!state.importing });
    if (path === '/imports/preview') return json({ id: jobId, digest: 'a'.repeat(64), expiresAt: '2026-12-10T23:00:00Z', candidates: [{ index: 0, sourceId: id, archivedRevisions: 2, definition: { name: 'Imported smoke', instruction: 'Check title', plan: null } }] });
    if (path === `/imports/${jobId}/apply`) return json({ items: [{ id, alreadyImported: false }], executed: false });
    if (path === '/schedules' && method === 'GET') return json(state.schedules || []);
    if (path === '/schedules' && method === 'POST') {
      state.schedules = [{ id: jobId, enabled: true, reason: 'authorized', run_count: 0, max_runs: 3,
        next_at: '2026-12-10T00:01:00Z', expires_at: '2026-12-11T00:00:00Z' }];
      return json(state.schedules[0], 201);
    }
    if (path === `/schedules/${jobId}/cancel`) { state.schedules[0].enabled = false; return json(state.schedules[0]); }
    if (path === "/compat/metrics") return json({ totalRuns: 58, passRate: 90, healedRuns: 2, savedTests: state.tests.length });
    if (path === '/artifacts/compare') return json({ changedPixels: 10, totalPixels: 100, changedRatio: 0.1 });
    if (path === `/compat/runs/${jobId}`) return json(state.runs[0]);
    if (path === "/compat/runs") return json(state.runs || []);
    if (path === "/jobs" && method === "GET") return json(state.job ? [state.job] : []);
    if (path === "/jobs" && method === "POST") {
      state.job = { id: jobId, kind: request.postDataJSON().kind, status: "queued", checkpoint: {} };
      return json(state.job, 202);
    }
    if (path === `/jobs/${jobId}/cancel`) { state.job.status = "cancelled"; return json(state.job); }
    if (path === `/jobs/${jobId}`) return json(state.job);
    if (path.endsWith("/revisions")) return json([{ revision: 3, snapshot: state.tests[0] }]);
    if (path === "/compat/tests" && method === "GET") return json(state.tests);
    if (path === "/compat/tests" && method === "POST") {
      const saved = { ...request.postDataJSON(), id: "33333333-3333-4333-8333-333333333333", revision: 1 };
      state.tests.push(saved); return json(saved);
    }
    if (path === `/compat/tests/${id}` && method === "PUT") {
      if (state.conflict) return json({ errorMessage: "The test changed; reload and review before saving again", currentRevision: 4 }, 409);
      const saved = { ...request.postDataJSON(), id, revision: 4 };
      if (state.normalize) {
        saved.configuration = { target_url: null, requirement_id: null, expected_outcome: null, variables: {}, generation_metadata: {}, ...saved.configuration };
        saved.plan = { ...saved.plan, steps: saved.plan.steps.map(step => ({ value: null, ...step })) };
      }
      state.tests[0] = saved; return json(saved);
    }
    if (path.startsWith("/compat/tests/") && method === "DELETE") {
      if (state.failDelete) return json({ errorMessage: "Deletion failed; inspect the library" }, 503);
      state.tests = state.tests.filter(row => path !== `/compat/tests/${row.id}`); return json({ status: "passed" });
    }
    return json({ errorMessage: `Unhandled fixture: ${method} ${path}` }, 404);
  });
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 10000 });
  return { page, state };
}

test('scheduled suites pin selected revisions, require repeated consent and reload without another write', async t => {
  const { page, state } = await workspace(t, { scheduling: true });
  await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await page.getByRole('checkbox', { name: 'Select Projects smoke', exact: true }).check();
  await page.getByRole('button', { name: 'Schedule selected', exact: true }).click();
  await capture(page, 'scheduled-suite-desktop');
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, 'scheduled-suite-mobile');
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  assert.equal(state.writes.length, 0);
  await page.getByLabel('I authorize repeated execution within these limits').check();
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  const write = state.writes[0];
  assert.deepEqual(write.body.tests, [{ test_id: id, revision: 3 }]);
  assert.equal(write.body.confirmRepeatedExecution, true); assert.ok(write.key);
  assert.equal(write.body.intervalMinutes, 60); assert.equal(write.body.maxRuns, 3);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.reload(); await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Cancel schedule', exact: true })).toBeVisible();
  assert.equal(state.writes.length, 1);
  await page.getByRole('button', { name: 'Cancel schedule', exact: true }).click();
  assert.equal(state.writes.length, 1);
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Cancel schedule', exact: true })).toHaveCount(0);
  assert.equal(state.writes[1].path, `/schedules/${jobId}/cancel`);
});

test("FastAPI mode loads all-time metrics and edits pinned definitions without losing provenance", async t => {
  const { page, state } = await workspace(t);
  await expect(page.getByText("FastAPI workspace", { exact: true })).toBeVisible();
  await expect(page.getByText("58", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Edit Projects smoke", exact: true }).click();
  await page.getByLabel("Test name", { exact: true }).fill("Revised smoke");
  await page.getByRole("button", { name: "Save revision", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Saved revision 4");
  await capture(page, "fastapi-runner-desktop");
  const write = state.writes.find(row => row.method === "PUT");
  assert.equal(write.body.expectedRevision, 3);
  assert.deepEqual(write.body.configuration.source_metadata, { origin: "review" });
  assert.deepEqual(write.body.plan, plan);
});

test('private artifacts compare selected run IDs without publishing a baseline or executing tests', async t => {
  const { page, state } = await workspace(t, { runs: [{ id: jobId, savedAt: '2026-12-10T00:00:00Z', status: 'passed', result: { testRevision: 3, artifacts: { trace: true, final: true }, steps: [] } }] });
  await page.getByRole('button', { name: 'Run History', exact: true }).click();
  await page.getByRole('button', { name: /passed.*Revision 3/ }).click();
  await expect(page.getByRole('link', { name: 'Download trace' })).toHaveAttribute('href', `/api/artifacts/${jobId}/trace`);
  await page.getByLabel('Reference run ID', { exact: true }).fill(id);
  await page.getByRole('button', { name: 'Compare selected runs', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('not a confirmed application bug');
  assert.deepEqual(state.writes.map(write => write.path), ['/artifacts/compare']);
  assert.equal(state.writes[0].body.baselineRunId, id);
});

test('reviewed import previews and selected confirmation cannot queue execution', async t => {
  const { page, state } = await workspace(t, { importing: true });
  await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await page.getByText('Reviewed imports', { exact: true }).click();
  await page.getByLabel('Definition export', { exact: true }).setInputFiles({ name: 'export.json', mimeType: 'application/json', buffer: Buffer.from('{}') });
  await page.getByRole('button', { name: 'Preview upload', exact: true }).click();
  await expect(page.getByLabel('Imported smoke', { exact: true })).toBeVisible();
  assert.deepEqual(state.writes.map(row => row.path), ['/imports/preview']);
  await page.getByLabel('Imported smoke', { exact: true }).check();
  await page.getByRole('button', { name: 'Import selected (1)', exact: true }).click();
  assert.equal(state.writes.length, 1);
  await expect(page.getByRole('dialog')).toContainText('native definitions start at revision 1');
  await page.getByRole('button', { name: 'Confirm', exact: true }).click();
  await expect(page.getByRole('status')).toContainText('No tests executed');
  assert.deepEqual(state.writes[1].body.selected, [0]);
  assert.equal(state.writes[1].body.digest, 'a'.repeat(64));
});

test('compact navigation and dark appearance persist while mobile navigation stays usable', async t => {
  const { page, state } = await workspace(t);
  await page.getByRole('button', { name: 'Collapse navigation', exact: true }).click();
  await expect(page.locator('main.fast-workspace')).toHaveAttribute('data-compact', 'true');
  await page.getByRole('button', { name: 'Use dark appearance', exact: true }).click();
  await expect(page.locator('main.fast-workspace')).toHaveAttribute('data-theme', 'dark');
  await capture(page, 'workspace-dark-runner-desktop');
  await page.getByRole('button', { name: 'Test Library', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Test Library', exact: true })).toBeVisible();
  await capture(page, 'workspace-dark-compact-desktop');
  await page.reload();
  await expect(page.locator('main.fast-workspace')).toHaveAttribute('data-compact', 'true');
  await expect(page.locator('main.fast-workspace')).toHaveAttribute('data-theme', 'dark');
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Open navigation', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Page Agent', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Run History', exact: true }).click();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await capture(page, 'workspace-dark-mobile');
  assert.equal(await page.locator('main.fast-workspace').evaluate(element => getComputedStyle(element).backgroundColor), 'rgb(25, 31, 34)');
  assert.equal(state.writes.length, 0);
});

test("duplicate retains lifecycle and configuration; filtered bulk delete reports failures", async t => {
  const { page, state } = await workspace(t);
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Duplicate Projects smoke", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("duplicated");
  const copy = state.writes[0].body;
  assert.deepEqual(copy.plan, plan); assert.equal(copy.configuration.category, "Regression");
  await page.getByRole("checkbox", { name: "Select all visible tests", exact: true }).check();
  state.failDelete = true;
  await page.getByRole("button", { name: "Delete selected (2)" }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("2 deletion(s) could not be confirmed");
  assert.equal(state.writes.filter(row => row.method === "DELETE").length, 2);
  assert.equal(state.tests.length, 2);
});

test("run requires review, pins revision and recovers job on reload without resubmission", async t => {
  const { page, state } = await workspace(t);
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Run Projects smoke", exact: true }).click();
  assert.equal(state.writes.length, 0);
  await expect(page.getByRole("dialog")).toContainText("Revision 3");
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect.poll(() => state.writes.length).toBe(1);
  assert.deepEqual(state.writes[0].body, { kind: "run", confirm_execution: true, tests: [{ test_id: id, revision: 3 }] });
  assert.ok(state.writes[0].key);
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("queued");
  await expect.poll(() => page.evaluate(() => sessionStorage.getItem("browserqa.fastapi.job"))).toBe(jobId);
  await page.reload();
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("queued");
  assert.equal(state.writes.length, 1);
  await page.getByRole("button", { name: "Cancel operation", exact: true }).click();
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("cancelled");
});

test("revision conflicts retain unsaved changes and never repeat the write", async t => {
  const { page, state } = await workspace(t, { conflict: true });
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Edit Projects smoke", exact: true }).click();
  await page.getByLabel("Test name", { exact: true }).fill("My unsaved edit");
  await page.getByRole("button", { name: "Save revision", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("reload and review");
  await expect(page.getByLabel("Test name", { exact: true })).toHaveValue("My unsaved edit");
  assert.equal(state.writes.length, 1);
});

test("plan generation asks consent and does not execute generated actions", async t => {
  const { page, state } = await workspace(t);
  await page.getByLabel("Test name", { exact: true }).fill("Generated");
  await page.getByLabel("Instructions", { exact: true }).fill("Check Projects");
  await page.getByRole("button", { name: "Generate plan", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("AI provider");
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect.poll(() => state.writes.length).toBe(1);
  assert.equal(state.writes[0].body.kind, "workflow_preview");
  state.job = { ...state.job, status: "completed", result: { preview: { status: "draft", plan, issues: [], parser: { source: "llm" }, coverage: "current_page_only" } } };
  await expect(page.getByRole("heading", { name: "Review required: draft" })).toBeVisible();
  await page.getByText("Advanced definition", { exact: true }).click();
  await expect(page.getByLabel("Plan JSON", { exact: true })).toHaveValue(JSON.stringify(plan, null, 2), { timeout: 6000 });
  assert.equal(state.writes.length, 1);
  await page.getByRole("button", { name: "Save test", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Saved revision 1");
  assert.equal(state.writes[1].body.configuration.generation_metadata.parser.source, "llm");
  assert.equal(state.writes[1].body.configuration.generation_metadata.coverage, "current_page_only");
});

test("unsaved changes cannot execute the older saved definition", async t => {
  const { page } = await workspace(t);
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Edit Projects smoke", exact: true }).click();
  await page.getByText("Advanced definition", { exact: true }).click();
  await page.getByLabel("Plan JSON", { exact: true }).fill(JSON.stringify({ ...plan, cleanup: [{ action: "check_visible", target: "Tasks" }] }));
  await expect(page.getByRole("button", { name: "Run saved revision 3", exact: true })).toBeDisabled();
});

test("completed job loads persisted execution evidence", async t => {
  const { page, state } = await workspace(t);
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Run Projects smoke", exact: true }).click();
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect.poll(() => state.writes.length).toBe(1);
  state.job = { ...state.job, status: "completed", checkpoint: { units: [] }, result: { status: "failed", tests: [] } };
  await page.getByRole("button", { name: "Test Runner", exact: true }).click();
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("completed", { timeout: 6000 });
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("QA outcome: failed");
});

test("setup and optional cleanup are editable alongside test steps", async t => {
  const { page, state } = await workspace(t);
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Edit Projects smoke", exact: true }).click();
  await page.getByRole("button", { name: "Add setup step", exact: true }).click();
  await page.getByLabel("setup 1 target", { exact: true }).fill("Projects");
  await page.getByLabel("setup 1 action", { exact: true }).selectOption("goto");
  await page.getByRole("button", { name: "Add cleanup step", exact: true }).click();
  await page.getByRole("button", { name: "Remove cleanup 1", exact: true }).click();
  await page.getByLabel("Expected outcome", { exact: true }).fill("Projects are visible");
  await page.getByRole("button", { name: "Save revision", exact: true }).click();
  await expect(page.getByRole("status")).toContainText("Saved revision 4");
  assert.deepEqual(state.writes[0].body.plan.setup, [{ action: "goto", target: "Projects" }]);
  assert.deepEqual(state.writes[0].body.plan.cleanup, []);
  assert.equal(state.writes[0].body.configuration.expected_outcome, "Projects are visible");
});

test("mobile workspace and review dialog stay within the viewport", async t => {
  const { page } = await workspace(t);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Open navigation", exact: true }).click();
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Run Projects smoke", exact: true }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await capture(page, "fastapi-review-mobile");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), true);
});

test("reopening the current completed job reconnects without resubmission", async t => {
  const { page, state } = await workspace(t, { job: { id: jobId, kind: "suite", status: "completed", checkpoint: {}, result: { status: "passed" } } });
  await page.getByRole("button", { name: /suite.*completed/ }).click();
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("QA outcome: passed");
  await page.getByRole("button", { name: /suite.*completed/ }).click();
  await expect(page.getByRole("region", { name: "Job progress" })).toContainText("QA outcome: passed");
  assert.equal(state.writes.length, 0);
});

test("server-normalized plans remain runnable after saving", async t => {
  const { page } = await workspace(t, { normalize: true });
  await page.getByRole("button", { name: "Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Edit Projects smoke", exact: true }).click();
  await page.getByRole("button", { name: "Save revision", exact: true }).click();
  await expect(page.getByRole("button", { name: "Run saved revision 4", exact: true })).toBeEnabled();
});
