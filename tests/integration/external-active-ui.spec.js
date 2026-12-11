import { expect, test } from "@playwright/test";

test("external Active analysis requires authorization and final approval", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Site Analysis" }).click();
  await page.getByRole("textbox", { name: "Website URL for analysis" }).fill("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Active", exact: true }).click();
  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText("Confirm that you are authorized to test this exact website.")).toBeVisible();

  await page.getByRole("checkbox", { name: /I am authorized/ }).check();
  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Approve external Active scan" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);

  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  await page.getByRole("button", { name: "Approve and analyze" }).click();
  await expect(page.getByRole("heading", { name: "Check coverage" })).toBeVisible({ timeout: 30000 });
  await expect(page.locator(".analysis-tools > div > div").filter({ hasText: "Login flow" })).toContainText("skipped");
});

test("SQL injection probe requires an explicit GET endpoint and reports limited coverage", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Site Analysis" }).click();
  await page.getByRole("textbox", { name: "Website URL for analysis" }).fill("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Active", exact: true }).click();
  await page.getByRole("checkbox", { name: /I am authorized/ }).check();
  await page.getByRole("checkbox", { name: "Inspect native required-field validation" }).uncheck();
  await page.getByRole("checkbox", { name: /SQL injection error probe/ }).check();
  await page.getByRole("textbox", { name: "Read-only GET URL" }).fill("http://127.0.0.1:5174/?q=books");
  await page.getByRole("textbox", { name: "GET parameter name" }).fill("q");
  await page.getByRole("spinbutton", { name: "Maximum pages" }).fill("1");
  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "Approve external Active scan" })).toContainText("up to three GET requests");
  await page.getByRole("button", { name: "Approve and analyze" }).click();
  await expect(page.locator(".analysis-tools > div > div").filter({ hasText: "SQL injection error probe" })).toContainText("inconclusive", { timeout: 30000 });
  await expect(page.locator(".analysis-tools > div > div").filter({ hasText: "SQL injection error probe" })).toContainText("does not rule out SQL injection");
});
