import { expect, test } from "@playwright/test";

test("a scan finding can be prepared as a traceable runnable recheck", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Site Analysis" }).click();
  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Risk-ranked findings" })).toBeVisible({ timeout: 30000 });
  await expect(page.getByText(/critical or major findings have no linked saved recheck/)).toBeVisible();
  await page.getByRole("button", { name: "Edit in Test Runner" }).first().click();
  await expect(page.getByRole("heading", { name: "Test Runner" })).toBeVisible();
  await expect(page.getByText("This instruction reruns the exact finding check", { exact: false })).toBeVisible();
  await expect(page.getByLabel("Requirement or finding key")).not.toBeEmpty();
  await expect(page.getByLabel("Instructions")).toHaveValue(/^Check that .+\.$/);
  const instruction = await page.getByLabel("Instructions").inputValue();
  expect(instruction).not.toContain("axe:");
  await page.getByRole("button", { name: "Run test" }).click();
  await expect(page.getByText(instruction.slice(0, -1), { exact: true })).toBeVisible({ timeout: 30000 });
});

test("a generated recheck runs directly from Site Analysis", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Site Analysis" }).click();
  await page.getByRole("button", { name: "Analyze site", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Risk-ranked findings" })).toBeVisible({ timeout: 30000 });
  await page.getByRole("button", { name: "Run recheck" }).first().click();
  await expect(page.getByRole("heading", { name: "Test Runner" })).toBeVisible();
  await expect(page.getByLabel("Instructions")).toHaveValue(/^Check that .+\.$/);
  await expect(page.getByText("Execution log")).toBeVisible({ timeout: 30000 });
});
