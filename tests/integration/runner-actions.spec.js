import { expect, test } from "@playwright/test";

test("runner keeps its run action below scenario fields without duplicate target actions", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");

  const scenario = page.locator(".composer-panel");
  const run = scenario.getByRole("button", { name: "Run test", exact: true });
  await expect(run).toBeVisible();
  await expect(page.getByRole("button", { name: "Run test", exact: true })).toHaveCount(1);
  await expect(page.getByRole("button", { name: "Use demo" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Analyze site" })).toHaveCount(0);

  const instructions = scenario.getByLabel("Instructions");
  expect((await run.boundingBox()).y).toBeGreaterThan((await instructions.boundingBox()).y);

  await instructions.fill("Check that page title contains Demo Target App.");
  await run.click();
  await expect(page.locator(".result-panel")).toContainText("passed", { timeout: 30000 });

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(run).toBeVisible();
  const footer = scenario.locator(".composer-actions");
  const footerBox = await footer.boundingBox();
  const runBox = await run.boundingBox();
  expect(runBox.x).toBeGreaterThanOrEqual(footerBox.x);
  expect(runBox.x + runBox.width).toBeLessThanOrEqual(footerBox.x + footerBox.width);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});
