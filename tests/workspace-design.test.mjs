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

async function workspace(t, width = 1440) {
  const context = await browser.newContext({ viewport: { width, height: 1000 } });
  t.after(() => context.close());
  const page = await context.newPage();
  await page.route("https://fonts.googleapis.com/**", route => route.abort());
  await page.route("**/api/**", route => {
    const path = new URL(route.request().url()).pathname;
    if (path.includes("/auth")) return route.fulfill({ json: { enabled: false, authenticated: true, user: { role: "owner" } } });
    if (path.endsWith("/health")) return route.fulfill({ json: { ok: true } });
    if (path.endsWith("/tests")) return route.fulfill({ json: [
      { id: "search", name: "Catalog search regression", instruction: "Click Search", targetUrl: "https://catalog.test/", createdAt: "2026-12-07T00:00:00Z" },
      { id: "login", name: "Login regression", instruction: "Click Login", targetUrl: "https://catalog.test/", createdAt: "2026-12-07T00:00:00Z" },
    ] });
    if (path.endsWith("/run-metrics")) return route.fulfill({ json: { totalExecutions: 24, passedExecutions: 20, healedExecutions: 3 } });
    return route.fulfill({ json: [] });
  });
  await page.goto(url, { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("heading", { name: "Test Runner", exact: true })).toBeVisible();
  return page;
}

test("compact sidebar preserves labelled navigation and persists across reload", async t => {
  const page = await workspace(t);
  const expanded = await page.locator(".app-sidebar").evaluate(el => el.getBoundingClientRect().width);
  await page.getByRole("button", { name: "Collapse sidebar", exact: true }).click();
  assert.ok(await page.locator(".app-sidebar").evaluate(el => el.getBoundingClientRect().width) < expanded);
  await page.getByRole("button", { name: "Site Analysis", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Site Analysis", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Site Analysis", exact: true })).toHaveAttribute("aria-current", "page");
  await page.reload();
  await expect(page.getByRole("button", { name: "Expand sidebar", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Expand sidebar", exact: true }).click();
  await expect(page.getByRole("button", { name: "Collapse sidebar", exact: true })).toBeVisible();
});

test("workspace search opens the library with the requested filter", async t => {
  const page = await workspace(t);
  await page.getByRole("searchbox", { name: "Search saved tests", exact: true }).fill("Catalog");
  await page.getByRole("searchbox", { name: "Search saved tests", exact: true }).press("Enter");
  await expect(page.getByText("Catalog search regression", { exact: true })).toBeVisible();
  await expect(page.getByText("Login regression", { exact: true })).toBeHidden();
});

test("light and dark workspaces fit desktop and mobile without hiding navigation", async t => {
  const page = await workspace(t);
  await mkdir("test-results", { recursive: true });
  for (const theme of ["dark", "light"]) {
    if (await page.locator("html").getAttribute("data-theme") !== theme) {
      await page.getByRole("button", { name: `Switch to ${theme} mode` }).click();
    }
    for (const view of ["Test Runner", "Site Analysis", "Page Agent", "Test Library", "Run History"]) {
      await page.getByRole("button", { name: view, exact: true }).click();
      await expect(page.getByRole("heading", { name: view, exact: true })).toBeVisible();
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${theme} ${view} overflow`);
      await page.mouse.move(0, 0);
      await page.screenshot({ path: `test-results/workspace-${theme}-${view.replaceAll(" ", "-")}.png`, fullPage: true });
    }
  }
  for (const width of [320, 768, 390]) {
    await page.setViewportSize({ width, height: 844 });
    for (const view of ["Test Runner", "Site Analysis", "Test Library", "Run History", "Page Agent"]) {
      await page.getByRole("button", { name: "Open navigation", exact: true }).click();
      await page.getByRole("button", { name: view, exact: true }).click();
      await expect(page.getByRole("heading", { name: view, exact: true })).toBeVisible();
      await expect.poll(() => page.locator(".app-sidebar").evaluate(el => el.getBoundingClientRect().right)).toBeLessThanOrEqual(1);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${width}px ${view} overflow`);
    }
  }
  await page.screenshot({ path: "test-results/workspace-mobile.png", fullPage: true });
});
