import { createServer } from "node:http";
import { expect, test } from "@playwright/test";

const demoUrl = "http://127.0.0.1:5173/";

test("passive scan runs all non-interactive checks and records active coverage", async ({ request }) => {
  const response = await request.post("/analyze-site", { data: { targetUrl: demoUrl, mode: "passive" } });
  expect(response.ok()).toBeTruthy();
  const report = await response.json();
  expect(report.toolResults).toHaveLength(16);
  expect(report.scan.config.mode).toBe("passive");
  expect(report.toolResults.filter((tool) => tool.mode === "passive").every((tool) => tool.status !== "skipped")).toBeTruthy();
  expect(report.toolResults.filter((tool) => tool.mode === "active").every((tool) => tool.status === "skipped" && tool.skippedReason.includes("Active mode"))).toBeTruthy();
  expect(report.issues.every((issue) => issue.evidence && issue.toolId && issue.rootCause?.assessment)).toBeTruthy();
});

test("dashboard highlights high-priority security findings and opens their filtered evidence", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Site Analysis" }).click();
  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  const security = page.getByRole("region", { name: "Security findings" });
  await expect(security).toBeVisible({ timeout: 30000 });
  await expect(security).toContainText(/high-priority security/i);
  await security.getByRole("button", { name: "Review security findings" }).click();
  await expect(page.getByRole("button", { name: /^Security \d+$/ })).toHaveClass(/active/);
  await expect(page.locator(".analysis-finding-copy small").first()).toContainText("Security");
});

test("active demo scan exercises every check without exposing credentials", async ({ request }) => {
  const response = await request.post("/analyze-site", { data: { targetUrl: demoUrl, mode: "active" } });
  expect(response.ok()).toBeTruthy();
  const report = await response.json();
  expect(report.toolResults).toHaveLength(16);
  expect(report.toolResults.filter((tool) => tool.toolId !== "sql_injection_checker").every((tool) => ["passed", "failed", "not_applicable"].includes(tool.status))).toBeTruthy();
  expect(report.toolResults.find((tool) => tool.toolId === "sql_injection_checker")).toMatchObject({ status: "skipped" });
  expect(report.toolResults.find((tool) => tool.toolId === "ssl_audit")).toMatchObject({ status: "not_applicable" });
  expect(report.toolResults.find((tool) => tool.toolId === "form_validator").actionsLog.length).toBeGreaterThan(0);
  expect(report.toolResults.find((tool) => tool.toolId === "session_persistence_checker").actionsLog.some((action) => action.action === "reload")).toBeTruthy();
  expect(JSON.stringify(report.toolResults)).not.toContain("password123");
});

test("active checks still execute against the changed demo DOM", async ({ request }) => {
  const response = await request.post("/analyze-site", { data: { targetUrl: `${demoUrl}?variant=changed`, mode: "active" } });
  expect(response.ok()).toBeTruthy();
  const report = await response.json();
  const activeTools = report.toolResults.filter((tool) => tool.mode === "active" && tool.toolId !== "sql_injection_checker");
  expect(activeTools).toHaveLength(4);
  expect(activeTools.every((tool) => ["passed", "failed"].includes(tool.status))).toBeTruthy();
  expect(activeTools.every((tool) => tool.actionsLog.length > 0)).toBeTruthy();
  expect(report.toolResults.filter((tool) => tool.status === "skipped").map((tool) => tool.toolId)).toEqual(["sql_injection_checker"]);
});

test("external Active mode rejects missing or mismatched approval", async ({ request }) => {
  let submissions = 0;
  const site = createServer((incoming, outgoing) => {
    if (incoming.method === "POST") submissions += 1;
    outgoing.setHeader("content-type", "text/html");
    outgoing.end('<html><head><title>External test</title></head><body><h1>External test</h1><form method="post"><button type="submit">Buy now</button></form></body></html>');
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));
  try {
    const targetUrl = `http://127.0.0.1:${site.address().port}/`;
    const response = await request.post("/analyze-site", { data: { targetUrl, mode: "active" } });
    expect(response.status()).toBe(400);
    expect(await response.json()).toMatchObject({ code: "INVALID_ACTIVE_SCOPE" });
    const mismatch = await request.post("/analyze-site", { data: { targetUrl, mode: "active", activeScope: { authorized: true, approved: true, authorizedOrigin: "http://example.com", allowedActions: ["button_click"], buttonName: "Show details", expectedText: "Details open" } } });
    expect(mismatch.status()).toBe(400);
    expect(submissions).toBe(0);
  } finally {
    await new Promise((resolve) => site.close(resolve));
  }
});

test("approved external checks inspect forms and one named harmless button", async ({ request }) => {
  let submissions = 0;
  const site = createServer((incoming, outgoing) => {
    if (incoming.method === "POST") submissions += 1;
    outgoing.setHeader("content-type", "text/html");
    outgoing.end('<html><head><title>Test</title></head><body><h1>Test</h1><form><input required aria-label="Email" type="email"><button type="submit">Submit</button></form><button type="button" onclick="document.getElementById(\'result\').textContent=\'Details open\'">Show details</button><p id="result"></p></body></html>');
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));
  try {
    const targetUrl = `http://127.0.0.1:${site.address().port}/`;
    const activeScope = { authorized: true, approved: true, authorizedOrigin: new URL(targetUrl).origin, allowedActions: ["form_validation", "button_click"], buttonName: "Show details", expectedText: "Details open" };
    const response = await request.post("/analyze-site", { data: { targetUrl, mode: "active", activeScope } });
    expect(response.ok()).toBeTruthy();
    const report = await response.json();
    expect(report.toolResults.find((tool) => tool.toolId === "form_validator")).toMatchObject({ status: "passed" });
    expect(report.toolResults.find((tool) => tool.toolId === "button_click_checker")).toMatchObject({ status: "passed" });
    expect(report.toolResults.find((tool) => tool.toolId === "login_flow_checker")).toMatchObject({ status: "skipped" });
    expect(report.toolResults.find((tool) => tool.toolId === "session_persistence_checker")).toMatchObject({ status: "skipped" });
    expect(report.scan.config.authorizedOrigin).toBe(activeScope.authorizedOrigin);
    expect(report.scan.config.toolsSelected).toContain("form_validator");
    expect(report.scan.config.toolsSelected).toContain("button_click_checker");
    expect(report.scan.config.toolsSelected).not.toContain("login_flow_checker");
    expect(submissions).toBe(0);
  } finally {
    await new Promise((resolve) => site.close(resolve));
  }
});

test("external button checks block network writes", async ({ request }) => {
  let submissions = 0;
  const site = createServer((incoming, outgoing) => {
    if (incoming.method === "POST") submissions += 1;
    outgoing.setHeader("content-type", "text/html");
    outgoing.end('<html><head><title>Test</title></head><body><h1>Test</h1><button type="button" onclick="fetch(\'/write\',{method:\'POST\'})">Show details</button><p>Ready</p></body></html>');
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));
  try {
    const targetUrl = `http://127.0.0.1:${site.address().port}/`;
    const activeScope = { authorized: true, approved: true, authorizedOrigin: new URL(targetUrl).origin, allowedActions: ["button_click"], buttonName: "Show details", expectedText: "Details open" };
    const response = await request.post("/analyze-site", { data: { targetUrl, mode: "active", activeScope } });
    expect(response.ok()).toBeTruthy();
    const report = await response.json();
    expect(report.toolResults.find((tool) => tool.toolId === "button_click_checker")).toMatchObject({ status: "not_applicable" });
    expect(submissions).toBe(0);
  } finally {
    await new Promise((resolve) => site.close(resolve));
  }
});

test("scan mode is validated before opening a browser", async ({ request }) => {
  const response = await request.post("/analyze-site", { data: { targetUrl: demoUrl, mode: "dangerous" } });
  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({ code: "INVALID_SCAN_MODE" });
});
