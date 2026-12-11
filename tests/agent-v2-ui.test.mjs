import { before, after, test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";
import { chromium, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
let vite, browser, url;
before(async () => {
  vite = await createServer({ configFile: fileURLToPath(new URL("../apps/dashboard/vite.config.js", import.meta.url)), root: fileURLToPath(new URL("../apps/dashboard", import.meta.url)),
    define: { "import.meta.env.VITE_API_URL": JSON.stringify("/api") }, logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
  await vite.listen(); url = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await vite?.close(); });

test("Legacy Page Agent runs drafts without publication and reopens matching conversations", async t => {
  const context = await browser.newContext(); t.after(() => context.close()); const page = await context.newPage();
  let creations = 0, publications = 0, submitted;
  const draft = { id: "draft", name: "Inspect Projects", category: "Projects", expected: "Projects visible", status: "ready", setupSteps: [], steps: [{ action: "check_visible", target: "Projects" }], cleanupSteps: [] };
  const session = { id: "legacy", goal: "Test the Projects Page", targetUrl: "http://127.0.0.1:5173/", useSavedSession: false,
    status: "completed", cases: [draft], controls: [], coverage: {}, events: [], draftCount: 1 };
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/agent/sessions") && route.request().method() === "POST") { creations++; return route.fulfill({ json: session }); }
    if (path.endsWith("/agent/sessions")) return route.fulfill({ json: [session] });
    if (path.endsWith("/agent/sessions/legacy")) return route.fulfill({ json: session });
    if (path.endsWith("/run-draft")) { submitted = route.request().postDataJSON(); return route.fulfill({ json: { id: "legacy-job", status: "queued" } }); }
    if (path.endsWith("/publish")) { publications++; return route.fulfill({ json: {} }); }
    if (path.endsWith("/jobs/legacy-job")) return route.fulfill({ json: { id: "legacy-job", status: "completed", result: { status: "passed", experimental: true, steps: [], savedRunId: "trial-history" } } });
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url); await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.getByLabel("Agent mode", { exact: true }).selectOption("legacy");
  await page.getByLabel("Testing goal").fill("test Projects Page");
  await expect(page.getByRole("button", { name: /Open existing drafts/ })).toBeVisible();
  await page.getByRole("button", { name: /Open existing drafts/ }).click();
  assert.equal(creations, 0);
  const toolbar = page.locator(".pa-draft-toolbar");
  await expect(toolbar).toBeVisible();
  const buttonBoxes = await toolbar.locator("button").evaluateAll(buttons => buttons.map(button => {
    const box = button.getBoundingClientRect(); return { y: box.y, height: box.height };
  }));
  assert.equal(buttonBoxes.length, 4);
  assert.ok(buttonBoxes.every(box => Math.abs(box.y - buttonBoxes[0].y) < 1 && box.height === 44), JSON.stringify(buttonBoxes));
  await expect(toolbar.getByRole("button", { name: "Edit", exact: true })).toHaveAttribute("title", "Edit draft test");
  await expect(toolbar.getByRole("button", { name: "Refine Inspect Projects in conversation", exact: true })).toHaveAttribute("title", "Refine in conversation");
  await expect(toolbar.getByRole("button", { name: "Save to Test Library", exact: true })).toHaveAttribute("title", "Save to Test Library");
  await page.getByRole("button", { name: "Run draft", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Run legacy draft" });
  await expect(dialog.getByText("check_visible - Projects", { exact: true })).toBeVisible();
  await dialog.getByRole("button", { name: "Run this draft", exact: true }).click();
  await expect(page.getByText("Experimental run: passed", { exact: true })).toBeVisible();
  assert.equal(publications, 0); assert.equal(submitted.reviewedDraft.id, "draft");
  await mkdir("test-results", { recursive: true });
  await page.screenshot({ path: "test-results/legacy-draft-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("tab", { name: "Evidence and tests", exact: true }).click();
  await expect.poll(() => page.locator(".app-sidebar").evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  assert.equal(await page.locator(".pa-evidence").evaluate(el => getComputedStyle(el).flexDirection), "column");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: "test-results/legacy-draft-mobile.png", fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await page.getByRole("button", { name: "Start exploring", exact: true }).click();
  await expect(page.getByRole("button", { name: "Run draft", exact: true })).toBeVisible();
  assert.equal(creations, 0);
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await page.getByRole("button", { name: "Start fresh exploration", exact: true }).click();
  assert.equal(creations, 1);
});

test("Execution log displays FastAPI diagnostics without selectorUsed", async t => {
  const context = await browser.newContext(); t.after(() => context.close()); const page = await context.newPage();
  const run = { id: "diagnostics", savedAt: "2026-11-21T08:00:00Z", status: "failed", durationMs: 1200, runCount: 1,
    result: { status: "failed", durationMs: 1200, steps: [
      { name: "Click Create", action: "click", phase: "test", status: "passed", durationMs: 100, wasHealed: true,
        oldSelector: 'role=button[name="Create"]', newSelector: 'role=button[name="Create Project"]',
        resolutionStrategy: "accessibility_text_similarity", confidence: 0.88 },
      { name: "Type into Owner", action: "type", phase: "setup", status: "passed", durationMs: 100,
        actionCorrection: "Selected an observed dropdown option instead of typing." },
      { name: "Set Progress", action: "set_range", phase: "test", status: "failed", durationMs: 100,
        errorMessage: '"Progress (%)" is disabled in the current form state.' },
      { name: "Old saved step", status: "passed", durationMs: 100 },
    ] } };
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/runs/diagnostics")) return route.fulfill({ json: run });
    if (path.endsWith("/runs")) return route.fulfill({ json: [run] });
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole("button", { name: "Run History", exact: true }).click();
  await page.locator(".history-item").first().click();
  const healed = page.locator(".step-item").filter({ hasText: "Click Create" });
  await expect(healed.getByText("accessibility_text_similarity", { exact: true })).toBeVisible();
  await expect(healed.getByText('role=button[name="Create Project"]', { exact: true })).toBeVisible();
  await expect(healed.getByText("Create -> Create Project", { exact: true })).toBeVisible();
  await expect(page.getByText("Selected an observed dropdown option instead of typing.", { exact: true })).toBeVisible();
  await expect(page.getByText('"Progress (%)" is disabled in the current form state.', { exact: true })).toBeVisible();
  await expect(page.locator(".step-item").last().locator(".step-details")).toHaveCount(0);
  await mkdir("test-results", { recursive: true });
  await page.screenshot({ path: "test-results/execution-log-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator(".app-sidebar").evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  await healed.scrollIntoViewIfNeeded();
  assert.ok(await healed.evaluate(el => el.getBoundingClientRect().right <= innerWidth));
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: "test-results/execution-log-mobile.png", fullPage: true });
});

test("Page Agent exposes LLM-led mode with explicit inspection consent", async t => {
  const context = await browser.newContext(); t.after(() => context.close()); const page = await context.newPage();
  let submitted, published;
  const control = { id: "owner", name: "Owner", role: "combobox", tag: "select", options: [{ label: "Ada", value: "internal-id", ref: "@option:ada", disabled: false }] };
  const step = { stateId: "state", controlRef: "owner", action: "select", value: "@option:ada", recordBinding: "" };
  const draft = { name: "Choose a valid owner", expected: "Owner is selected", expectationSource: "observed", category: "Form", requirementId: "", evidence: ["state"], prerequisites: [], testData: [], setupSteps: [], steps: [step], assertions: [{ ...step, action: "check_visible", value: "" }], cleanupSteps: [] };
  const session = { id: "v2", agentVersion: 2, goal: "Inspect catalog", targetUrl: "https://staging.example/", status: "completed", graph: { states: [{ id: "state", title: "Catalog", url: "https://staging.example/", controls: [control], observationMetadata: { settled: false, frames: [{ beforeFiltering: 240, afterFiltering: 220, retained: 200, omittedByCap: 20, omittedHidden: 20 }] } }], edges: [], skipped: [] }, cases: [{ ...draft, id: "case", draft, status: "needs_review", reasons: [], warnings: [{ code: "input_echo", message: "An input echo does not demonstrate persistence." }], critic: { decision: "accept", reasons: [] } }], events: [], controls: [], coverage: {}, usage: [], contextDiagnostics: [{ role: "explore", payloadBytes: 17900, omittedControls: 12 }] };
  page.on("pageerror", error => console.error("Agent UI error:", error.message));
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/agent/sessions") && route.request().method() === "POST") {
      submitted = route.request().postDataJSON();
      return route.fulfill({ json: session });
    }
    if (path.endsWith("/publish")) { published = route.request().postDataJSON(); return route.fulfill({ json: { id: "saved" } }); }
    if (path.endsWith("/agent/sessions/v2")) return route.fulfill({ json: session });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url); await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await expect(page.getByLabel("Agent mode", { exact: true })).toHaveValue("llm_v2");
  await page.getByLabel("Website URL").fill("https://staging.example/");
  await page.getByLabel("Testing goal").fill("Inspect catalog");
  await page.getByRole("checkbox", { name: /authorized to inspect/ }).check();
  await page.getByRole("button", { name: "Start exploring", exact: true }).click();
  await expect(page.getByText("State map", { exact: true })).toBeVisible();
  assert.equal(submitted.agentMode, "llm_v2"); assert.equal(submitted.agentOptions.maxPages, 20);
  await page.getByText("Evidence diagnostics", { exact: true }).click();
  await expect(page.getByText(/20 controls omitted by the frame cap/)).toBeVisible();
  await expect(page.getByText(/12 controls omitted from model context/)).toBeVisible();
  await expect(page.getByText("An input echo does not demonstrate persistence.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(page.getByRole("dialog").getByLabel("Test step 1 value", { exact: true })).toHaveValue("@option:ada");
  await expect(page.getByRole('dialog').getByLabel('Outcome classification', { exact: true })).toHaveValue('unspecified');
  await page.getByRole("button", { name: "Close editor" }).click();
  await page.getByRole("button", { name: "Save to Test Library", exact: true }).click();
  await page.getByRole("button", { name: "Publish reviewed test", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  assert.deepEqual(published, { reviewed: true, allowWrites: false });
  await mkdir("test-results", { recursive: true });
  await page.screenshot({ path: "test-results/agent-v2-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('tab', { name: 'Evidence and tests' }).click();
  await expect(page.getByText('State map', { exact: true })).toBeVisible();
  await expect.poll(() => page.locator('.app-sidebar').evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  assert.equal(await page.locator('.pa-evidence').evaluate(el => getComputedStyle(el).flexDirection), 'column');
  await page.screenshot({ path: "test-results/agent-v2-mobile.png", fullPage: true });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});

test("Page Agent displays a persistent provider countdown and polls until resumed", async t => {
  const context = await browser.newContext(); t.after(() => context.close()); const page = await context.newPage();
  let complete = false, detailCalls = 0;
  const session = { id: "waiting", agentVersion: 2, goal: "Wait for provider test", targetUrl: "https://staging.example/",
    status: "waiting_for_provider", retryAt: Date.now() / 1000 + 60, waitingRole: "plan",
    graph: { states: [], edges: [], skipped: [] }, cases: [], events: [], controls: [], coverage: {}, usage: [] };
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/agent/sessions/waiting")) {
      detailCalls++; if (complete) session.status = "completed";
      return route.fulfill({ json: session });
    }
    if (path.endsWith("/agent/sessions")) return route.fulfill({ json: [session] });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.getByRole("button", { name: /^Wait for provider test/ }).click();
  await expect(page.getByText("Waiting for provider", { exact: true })).toBeVisible();
  await expect(page.locator(".pa-provider-wait time")).toContainText(/\d+ seconds/);
  await expect(page.getByRole("button", { name: "Retry", exact: true })).toHaveCount(0);
  await expect(page.getByText("Generation stopped", { exact: true })).toHaveCount(0);
  await page.screenshot({ path: "test-results/agent-provider-wait-desktop.png", fullPage: true });
  await page.reload();
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.getByRole("button", { name: /^Wait for provider test/ }).click();
  await expect(page.getByText("Waiting for provider", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator('.app-sidebar').evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  await expect(page.locator(".pa-provider-wait")).toBeInViewport();
  await page.screenshot({ path: "test-results/agent-provider-wait-mobile.png", fullPage: true });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  const before = detailCalls; complete = true;
  await expect.poll(() => detailCalls).toBeGreaterThan(before);
  await expect(page.locator(".pa-provider-wait")).toHaveCount(0);
});

test("Page Agent runs an experimental draft without publishing and retains its result", async t => {
  const context = await browser.newContext(); t.after(() => context.close()); const page = await context.newPage();
  let runRequest, published = 0;
  const step = { stateId: "state", controlRef: "field", action: "clear", value: "", recordBinding: "" };
  const draft = { name: "Try required title", expected: "Title is invalid when empty", expectationSource: "hypothesis",
    category: "Validation", requirementId: "", evidence: ["state"], prerequisites: [], testData: [], setupSteps: [],
    steps: [step], assertions: [{ ...step, action: "check_invalid" }], cleanupSteps: [] };
  const session = { id: "trial", agentVersion: 2, goal: "Inspect trial form", targetUrl: "https://staging.example/", status: "completed",
    graph: { states: [{ id: "state", title: "Form", url: "https://staging.example/", controls: [{ id: "field", name: "Title", role: "textbox", tag: "input", type: "text", required: true }] }], edges: [], skipped: [] },
    cases: [{ ...draft, id: "case", draft, status: "needs_review", reasons: ["Confirm expected outcome"], critic: null }], events: [], controls: [], coverage: {}, usage: [] };
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/run-draft")) {
      runRequest = route.request().postDataJSON();
      session.cases[0].lastDraftRun = { id: "trial-job", draftRunId: "snapshot" };
      return route.fulfill({ status: 202, json: { id: "trial-job", draftRunId: "snapshot", status: "queued" } });
    }
    if (path.endsWith("/jobs/trial-job")) return route.fulfill({ json: { id: "trial-job", status: "completed", result: {
      status: "passed", experimental: true, expectationConfirmed: false, savedRunId: "trial-history",
      steps: [{ name: "clear Title", phase: "test", status: "passed" }, { name: "check_invalid Title", phase: "assertion", status: "passed" }] } } });
    if (path.endsWith("/publish")) { published++; return route.fulfill({ json: {} }); }
    if (path.endsWith("/agent/sessions/trial")) return route.fulfill({ json: session });
    if (path.endsWith("/agent/sessions")) return route.fulfill({ json: [session] });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    return route.fulfill({ json: [] });
  });
  async function openSession() {
    await page.getByRole("button", { name: "Page Agent", exact: true }).click();
    await page.getByRole("button", { name: /^Inspect trial form/ }).click();
  }
  await page.goto(url); await openSession();
  await page.getByRole("button", { name: "Run draft", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("Unconfirmed expected outcome");
  await page.getByRole("button", { name: "Run this draft", exact: true }).click();
  await expect(page.getByText("Experimental run: passed", { exact: true })).toBeVisible();
  await expect(page.getByText("Experimental run: passed", { exact: true })).toBeInViewport();
  assert.equal(runRequest.reviewed, true);
  assert.equal(runRequest.allowWrites, false);
  assert.deepEqual(runRequest.reviewedDraft, draft);
  assert.ok(runRequest.requestId);
  assert.equal(published, 0);
  await expect(page.getByText("needs review", { exact: true })).toBeVisible();
  await page.screenshot({ path: "test-results/agent-draft-run-desktop.png", fullPage: true });
  await page.reload(); await openSession();
  await expect(page.getByText("Experimental run: passed", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator('.app-sidebar').evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  await page.getByRole("tab", { name: "Evidence and tests" }).click();
  await expect(page.getByText("Experimental run: passed", { exact: true })).toBeVisible();
  await page.screenshot({ path: "test-results/agent-draft-run-mobile.png", fullPage: true });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
});
