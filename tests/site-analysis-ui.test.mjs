import { before, after, test } from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { mkdir } from "node:fs/promises";
import { createServer } from "vite";
import { chromium, expect } from "@playwright/test";

let vite, browser, url;
before(async () => {
  vite = await createServer({ configFile: fileURLToPath(new URL("../apps/dashboard/vite.config.js", import.meta.url)),
    root: fileURLToPath(new URL("../apps/dashboard", import.meta.url)), define: { "import.meta.env.VITE_API_URL": JSON.stringify("/api") },
    logLevel: "silent", server: { host: "127.0.0.1", port: 0 } });
  await vite.listen(); url = `http://127.0.0.1:${vite.httpServer.address().port}`;
  browser = await chromium.launch({ headless: true });
});
after(async () => { await browser?.close(); await vite?.close(); });

test("site review separates evidence-backed priorities from unverified concerns on desktop/mobile", async t => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
  t.after(() => context.close());
  const page = await context.newPage();
  const issue = { id: "network", title: "Search API returned HTTP 503", rule: "failed_resource_response", severity: "Major", category: "network",
    categoryLabel: "Network", observed: "GET /search returned HTTP 503", evidence: "HTTP 503", expected: "Search responds successfully", recommendation: "Repair API",
    url: "https://catalog.test/", location: "/", suite: { name: "Search", cases: [] } };
  const report = { scan: { id: "scan" }, targetUrl: "https://catalog.test/", startedAt: "2026-11-30T00:00:00Z", finishedAt: "2026-11-30T00:00:05Z",
    issues: [issue], summary: { pages: 1, critical: 0, major: 1, minor: 0, suites: 0 }, pages: [], suites: [], limitations: [], coverage: { status: "partial" },
    conclusion: { source: "llm", reviewVersion: 1, overview: "The search service needs investigation.",
      priorities: [{ findingId: "network", impact: "Customers may not find products", likelyCause: "Cause unverified", solution: "Check the API and retest" }],
      concerns: [{ title: "Search outcome needs an authorized trial", status: "needs_verification", impact: "Search results were not exercised",
        verification: "Search for a known item in staging and verify inclusion", evidence: [{ id: "form", url: "https://catalog.test/", kind: "form", details: { name: "Search catalog" } }] }],
      limitations: ["No forms submitted."], metadata: { inputTokens: 120, outputTokens: 80 }, context: { omittedEvidence: 5, omittedFindings: 0 } } };
  let reviewed;
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/jobs") && route.request().method() === "POST") {
      reviewed = route.request().postDataJSON();
      return route.fulfill({ json: { id: "review", status: "completed", result: report } });
    }
    if (path.endsWith("/scans/scan")) return route.fulfill({ json: report });
    if (path.endsWith("/scans")) return route.fulfill({ json: [{ id: "scan", targetUrl: report.targetUrl, startedAt: report.startedAt }] });
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url);
  await page.getByRole("button", { name: "Site Analysis", exact: true }).click();
  await page.getByLabel("Saved analysis", { exact: true }).selectOption("scan");
  await expect(page.getByText("Unverified hypothesis", { exact: true })).toBeVisible();
  await expect(page.getByText("Search for a known item in staging and verify inclusion", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Review saved evidence", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Review saved evidence", exact: true }).click();
  assert.equal(reviewed.kind, "summary");
  assert.equal(reviewed.input.scanId, "scan");
  await page.getByRole("button", { name: "Inspect finding", exact: true }).click();
  await expect(page.getByLabel("Finding details", { exact: true }).getByRole("heading", { name: issue.title })).toBeVisible();
  await mkdir("test-results", { recursive: true });
  await page.screenshot({ path: "test-results/site-intelligence-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect.poll(() => page.locator(".app-sidebar").evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await page.screenshot({ path: "test-results/site-intelligence-mobile.png", fullPage: true });
});
