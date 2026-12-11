import { test, expect } from "@playwright/test";

test("workflow generator exposes editable input and handles unavailable AI", async ({ page }) => {
  await page.route("**/ai/status", route => route.fulfill({ json: { configured: false, dailyBudget: 100000, today: [], models: {} } }));
  await page.goto("http://127.0.0.1:5174");
  await expect(page.getByLabel("Workflow description")).toBeVisible();
  await page.getByLabel("Workflow description").fill("Search for a course and open the result");
  await expect(page.getByRole("button", { name: "Generate steps", exact: true })).toBeDisabled();
  await expect(page.getByText("AI is not configured.")).toBeVisible();
});

test("result inspector identifies LLM instruction parsing", async ({ page }) => {
  await page.route("**/jobs", route => route.fulfill({ json: {
    status: "completed", result: { status: "passed", durationMs: 1, steps: [],
      parser: { source: "llm", model: "openai/gpt-oss-20b", latencyMs: 50 } },
  } }));
  await page.goto("http://127.0.0.1:5174");
  await page.getByLabel("Instructions").fill("Fill the Email field with user@example.com.");
  await page.getByRole("button", { name: "Run test", exact: true }).click();
  await expect(page.locator(".parser-summary")).toContainText("openai/gpt-oss-20b");
});
