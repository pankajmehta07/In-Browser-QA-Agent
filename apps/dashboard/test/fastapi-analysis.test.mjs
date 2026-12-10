import assert from "node:assert/strict";
import { before, after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { mkdir } from "node:fs/promises";
import { createServer } from "vite";
import { chromium, expect } from "@playwright/test";
import { blockForeignRequests } from "./browser-fixture.mjs";

const id = "11111111-1111-4111-8111-111111111111";
const created = "22222222-2222-4222-8222-222222222222";
let server, browser, url;
before(async () => {
  server = await createServer({ configFile: false, root: fileURLToPath(new URL("../", import.meta.url)),
    define: { "import.meta.env.VITE_DASHBOARD_BACKEND": JSON.stringify("fastapi") }, logLevel: "silent",
    server: { host: "127.0.0.1", port: 0 } });
  await server.listen(); url = `http://127.0.0.1:${server.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await server?.close(); });

async function setup(t) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: "reduce" });
  t.after(() => context.close());
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  await blockForeignRequests(page, new URL(url).origin);
  const state = { writes: [], job: null, row: { job_id: id, revision: 1, job_status: "completed", report: {
    version: 1, target: "https://staging.example/projects", status: "partial", pages: [{ location: "https://staging.example/projects", http_status: 200 }],
    findings: [{ id: "observed-1", title: "Unnamed controls", rule: "missing_accessible_name", severity: "medium",
      observed: "2 controls lacked names", location: "https://staging.example/projects", basis: "observed", recheckable: true }],
    diagnostics: { cross_origin_dependency: 2 }, limitations: ["Unauthenticated observation"], requests: 6, bytes: 4000 } } };
  await page.route("**/api/**", async route => {
    const request = route.request(), path = new URL(request.url()).pathname.replace("/api", "");
    const reply = value => route.fulfill({ contentType: "application/json", body: JSON.stringify(value) });
    if (request.method() !== "GET") state.writes.push({ path, body: request.postDataJSON() });
    if (path === "/compat/health") return reply({ ok: true });
    if (path === "/compat/metrics") return reply({ totalRuns: 0, savedTests: 0 });
    if (["/compat/tests", "/compat/runs"].includes(path)) return reply([]);
    if (path === "/site-analysis/configuration") return reply({ enabled: true, ready: true, target: state.row.report.target, activeEnabled: true, reviewEnabled: true });
    if (path === "/site-analysis") return reply([{ job_id: id, revision: 1, target: state.row.report.target, scan_status: "partial", job_status: "completed", findings: 1, pages: 1 }]);
    if (path.endsWith("/workbook")) return route.fulfill({ headers: { "content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "content-disposition": `attachment; filename="site-analysis-${id}.xlsx"` }, body: Buffer.from("PK-fixture") });
    if (path.endsWith("/review")) {
      state.row.review = { classification: "advisory", review: { summary: "Confirm names using the audit.", priorities: [{ finding_id: "observed-1", rationale: "Controls may be unclear.", next_check: "Check accessible names." }] }, metadata: { budgetTokens: 200 } };
      state.row.review_report_revision = 1;
      return reply(state.row.review);
    }
    if (path.startsWith("/site-analysis/")) return reply(state.row);
    if (path === "/jobs" && request.method() === "POST") { state.job = { id: created, status: "queued", kind: request.postDataJSON().kind, checkpoint: {} }; return reply(state.job); }
    if (path === "/jobs") return reply(state.job ? [state.job] : []);
    if (path.endsWith("/cancel")) { state.job.status = "cancelled"; return reply(state.job); }
    if (path.startsWith("/jobs/")) return reply(state.job);
    return route.fulfill({ status: 404, body: "{}" });
  });
  await page.goto(url, { waitUntil: "domcontentloaded", timeout: 10000 });
  await page.getByRole("button", { name: "Site Analysis", exact: true }).click();
  return { page, state };
}

test("saved analysis shows partial evidence and diagnostics without calling a provider", async t => {
  const { page, state } = await setup(t);
  await page.getByRole("button", { name: "Inspect scan 11111111" }).click();
  await expect(page.getByRole("heading", { name: "Unnamed controls" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Inspect scan 11111111" })).toHaveCSS("display", "grid");
  await expect(page.getByRole("button", { name: "Inspect scan 11111111" })).toHaveCSS("grid-template-columns", /^\d+(\.\d+)?px$/);
  await expect(page.getByText("cross_origin_dependency: 2", { exact: true })).toBeVisible();
  await expect(page.getByText("partial", { exact: true })).toBeVisible();
  assert.equal(state.writes.length, 0);
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download workbook" }).click();
  assert.ok((await download).suggestedFilename().endsWith(".xlsx"));
});

test("passive scan requires confirmation and reload never resubmits the job", async t => {
  const { page, state } = await setup(t);
  await page.getByRole("button", { name: "Scan site", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("staging.example");
  assert.equal(state.writes.length, 0);
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByRole("region", { name: "Scan progress" })).toContainText("queued");
  assert.equal(state.writes[0].body.kind, "site_scan");
  assert.equal(state.writes[0].body.confirm_page_read, true);
  await page.reload();
  await page.getByRole("button", { name: "Site Analysis", exact: true }).click();
  await expect(page.getByRole("region", { name: "Scan progress" })).toContainText("queued");
  assert.equal(state.writes.length, 1);
});

test("LLM review is explicit, evidence-revision bound and labeled advisory", async t => {
  const { page, state } = await setup(t);
  await page.getByRole("button", { name: "Inspect scan 11111111" }).click();
  await page.getByRole("button", { name: "Request AI review", exact: true }).click();
  await expect(page.getByRole("dialog")).toContainText("provider");
  assert.equal(state.writes.length, 0);
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Advisory review" })).toBeVisible();
  await expect(page.getByText("Confirm names using the audit.", { exact: true })).toBeVisible();
  assert.deepEqual(state.writes[0].body, { allowAI: true, expectedRevision: 1 });
});

test("a finding recheck submits only a pinned observed reference after consent", async t => {
  const { page, state } = await setup(t);
  await page.getByRole("button", { name: "Inspect scan 11111111" }).click();
  await page.getByRole("button", { name: "Recheck Unnamed controls" }).click();
  assert.equal(state.writes.length, 0);
  await page.getByRole("button", { name: "Confirm", exact: true }).click();
  await expect(page.getByRole("region", { name: "Scan progress" })).toContainText("queued");
  assert.deepEqual(state.writes[0].body.recheck, { scan_id: id, revision: 1, finding_id: "observed-1" });
  assert.equal(state.writes[0].body.expected_scan_origin, "https://staging.example");
  assert.equal(state.writes[0].body.kind, "site_scan");
});

test("mobile analysis keeps findings and consent inside the viewport", async t => {
  const { page } = await setup(t);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Inspect scan 11111111" }).click();
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
  if (process.env.BROWSERQA_CAPTURE_UI === "1") {
    const directory = fileURLToPath(new URL("../../../output/playwright/", import.meta.url));
    await mkdir(directory, { recursive: true });
    await page.screenshot({ path: `${directory}/analysis-mobile.png`, fullPage: true });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.screenshot({ path: `${directory}/analysis-desktop.png`, fullPage: false });
  }
});
