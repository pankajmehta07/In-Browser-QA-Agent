import { test, expect } from "@playwright/test";

test("owner schedules selected saved tests and can pause, resume, and delete", async ({ page, request }) => {
  const created = await request.post("/tests", { data: { name: `Schedule fixture ${Date.now()}`, targetUrl: "http://127.0.0.1:5173/", instruction: "Check that Login is visible.", variant: "original", reruns: 1 } });
  expect(created.ok()).toBeTruthy();
  const saved = await created.json();
  try {
    await page.goto("http://127.0.0.1:5174/");
    await page.getByRole("button", { name: /Test Library/ }).click();
    await page.getByLabel(`Select ${saved.name}`).check();
    await page.getByLabel("Schedule name").fill("Daily fixture checks");
    await page.getByRole("button", { name: "Schedule 1 selected" }).click();
    const section = page.getByRole("region", { name: "Scheduled suites" });
    await expect(section.getByText("Daily fixture checks")).toBeVisible();
    await section.getByRole("button", { name: "Pause" }).click();
    await expect(section.getByText("Paused")).toBeVisible();
    await section.getByRole("button", { name: "Resume" }).click();
    await expect(section.getByText(/Next run/)).toBeVisible();
    await section.getByRole("button", { name: "Delete schedule Daily fixture checks" }).click();
    await expect(section.getByText("Daily fixture checks")).toHaveCount(0);
  } finally { await request.delete(`/tests/${saved.id}`); }
});
