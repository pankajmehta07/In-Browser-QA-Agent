import { expect, test } from "@playwright/test";

test("selects matching tests and deletes only those after confirmation", async ({ page, request }) => {
  const marker = `Bulk delete ${Date.now()}`;
  const created = [];
  try {
    for (const name of [`${marker} A`, `${marker} B`, `Keep ${marker}`]) {
      const response = await request.post("/tests", { data: { name, instruction: "Go to Login." } });
      expect(response.ok()).toBeTruthy();
      created.push(await response.json());
    }
    await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
    await page.getByRole("button", { name: /Test Library/ }).click();
    const totalTests = (await (await request.get("/tests")).json()).length;
    await page.getByRole("button", { name: `Select all ${totalTests} tests` }).click();
    await expect(page.getByRole("status").filter({ hasText: `${totalTests} selected` })).toBeVisible();
    await page.getByRole("button", { name: "Clear selection" }).click();
    await expect(page.getByRole("status").filter({ hasText: "0 selected" })).toBeVisible();
    await page.getByRole("textbox", { name: "Search saved tests" }).fill(marker);
    await expect(page.locator(".test-row").filter({ hasText: marker })).toHaveCount(3);
    await page.getByRole("checkbox", { name: "Select all visible tests" }).check();
    await page.getByRole("checkbox", { name: `Select Keep ${marker}` }).uncheck();
    await page.getByRole("button", { name: "Delete selected (2)" }).click();
    await expect(page.getByRole("dialog")).toContainText("2 selected tests");
    await page.getByRole("button", { name: "Cancel" }).click();
    await expect(page.locator(".test-row").filter({ hasText: marker })).toHaveCount(3);
    await page.getByRole("button", { name: "Delete selected (2)" }).click();
    await page.getByRole("dialog").getByRole("button", { name: "Delete 2 tests" }).click();
    await expect(page.getByText("2 saved tests deleted.")).toBeVisible();
    await expect(page.locator(".test-row").filter({ hasText: marker })).toHaveCount(1);
    const remaining = await (await request.get("/tests")).json();
    expect(remaining.some((item) => item.id === created[0].id || item.id === created[1].id)).toBe(false);
    expect(remaining.some((item) => item.id === created[2].id)).toBe(true);
  } finally {
    for (const item of created) await request.delete(`/tests/${item.id}`);
  }
});
