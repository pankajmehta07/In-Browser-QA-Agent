import { before, after, test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { mkdir } from "node:fs/promises";
import { createServer } from "vite";
import { chromium, expect } from "@playwright/test";

let vite, browser, url;
before(async () => {
  vite = await createServer({ configFile: fileURLToPath(new URL("../apps/dashboard/vite.config.js", import.meta.url)), root: fileURLToPath(new URL("../apps/dashboard", import.meta.url)),
    define: { "import.meta.env.VITE_API_URL": JSON.stringify("/api") }, logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
  await vite.listen(); url = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await vite?.close(); });

test("adaptive mode authorizes once, shows executed drafts, and fits desktop/mobile", async t => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  t.after(() => context.close());
  const page = await context.newPage();
  const intent = { name: "Search results", expected: "Relevant books appear", category: "Search", expectationSource: "hypothesis", requirementId: "", objectives: ["Search"],
    prerequisites: [], testData: [], setupSteps: [], cleanupSteps: [], steps: [{ action: "type", target: { name: "Search", role: "textbox", containerName: "", containerRole: "" }, value: "book", recordBinding: "" }],
    assertions: [{ action: "check_contains", target: { name: "Results", role: "list", containerName: "", containerRole: "" }, value: "book", recordBinding: "" }] };
  const session = { id: "v3", agentVersion: 3, goal: "Test search", targetUrl: "https://site.test/", status: "completed",
    options: { maxActions: 60 }, authorization: { profile: "browse", navigationOrigins: ["https://site.test"] }, events: [], usage: [],
    coverage: { mappedPages: 1, observedStates: 2, executedCases: 1 }, objectives: [{ id: "search", text: "Search", status: "executed" }],
    graph: { states: [], edges: [], skipped: [] }, preflight: { blockedDependencies: [] }, journal: [], cases: [{ ...intent, id: "case", draft: intent, reasons: [], status: "ready",
      intentDigest: "original-digest", lastRun: { status: "passed", expectationConfirmed: false, steps: [{ name: "type Search", phase: "test", status: "passed", durationMs: 20 }] } }] };
  let submitted, runs = 0, publications = 0, feedback;
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/refine")) {
      feedback = route.request().postDataJSON();
      session.cases[0].name = "Search with meaningful assertions";
      session.cases[0].draft.name = session.cases[0].name;
      session.summary = "Draft updated from your feedback. This revision has not been run or published.";
      session.lastOperation = "draft_refinement";
      session.cases[0].intentDigest = "revised-digest";
      delete session.cases[0].lastRun;
      return route.fulfill({ json: session });
    }
    if (path.endsWith("/agent/sessions") && route.request().method() === "POST") { submitted = route.request().postDataJSON(); return route.fulfill({ json: session }); }
    if (path.endsWith("/agent/sessions")) return route.fulfill({ json: [] });
    if (path.endsWith("/agent/sessions/v3")) return route.fulfill({ json: session });
    if (path.endsWith("/run-draft")) { runs++; return route.fulfill({ json: { id: "trial", status: "completed", result: { status: "passed", experimental: true, steps: [] } } }); }
    if (path.endsWith("/jobs/trial")) return route.fulfill({ json: { id: "trial", status: "completed", result: { status: "passed", experimental: true, steps: [] } } });
    if (path.endsWith("/publish")) { publications++; return route.fulfill({ json: {} }); }
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole("button", { name: "Page Agent", exact: true }).click();
  await page.getByLabel("Agent mode", { exact: true }).selectOption("llm_v3");
  await page.getByLabel("Website URL", { exact: true }).fill("https://site.test/");
  await page.getByLabel("Testing goal").fill("Test search");
  await page.getByLabel("I own or am authorized to inspect this website").check();
  await page.getByRole("button", { name: "Start exploring", exact: true }).click();
  await expect(page.getByText("Experimental run: passed", { exact: true })).toBeVisible();
  assert.equal(submitted.agentMode, "llm_v3");
  assert.equal(submitted.agentOptions.autoRun, true);
  assert.equal(submitted.agentOptions.authorization.profile, "browse");
  assert.equal(submitted.agentOptions.profile, "planner_only");
  await page.getByRole("button", { name: "Run draft", exact: true }).click();
  assert.equal(runs, 1); assert.equal(publications, 0);
  await page.getByRole("button", { name: "Edit Search results", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Edit adaptive test" })).toBeVisible();
  await page.getByRole("button", { name: "Close editor", exact: true }).click();
  await expect(page.getByRole("button", { name: "Refine Search results in conversation", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Refine Search results in conversation", exact: true }).click();
  await page.getByLabel("Draft feedback", { exact: true }).fill("Check meaningful result inclusion, not just visibility.");
  await page.getByRole("button", { name: "Send feedback", exact: true }).click();
  await expect(page.getByLabel("Evidence and tests", { exact: true }).getByText("Search with meaningful assertions", { exact: true })).toBeVisible();
  assert.equal(feedback.intentDigest, "original-digest");
  assert.match(feedback.feedback, /meaningful result/);
  assert.equal(runs, 1); assert.equal(publications, 0);
  await expect(page.getByText("Experimental run: passed", { exact: true })).toHaveCount(0);
  await mkdir("test-results", { recursive: true });
  await page.screenshot({ path: "test-results/agent-v3-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator(".app-sidebar").evaluate(element => element.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  await page.getByRole("tab", { name: "Evidence and tests", exact: true }).click();
  await expect(page.getByRole("button", { name: "Run draft", exact: true })).toBeVisible();
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: "test-results/agent-v3-mobile.png", fullPage: true });
  await page.getByRole("button", { name: "Refine Search with meaningful assertions in conversation", exact: true }).click();
  await expect(page.getByLabel("Draft feedback", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Draft to refine", { exact: true })).toHaveValue("case");
  await page.screenshot({ path: "test-results/agent-v3-mobile-feedback.png", fullPage: true });
});
