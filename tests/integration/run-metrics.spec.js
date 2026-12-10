import { expect, test } from "@playwright/test";

test("run metrics persist and increment after a real execution", async ({ request }) => {
  const beforeResponse = await request.get("/run-metrics");
  expect(beforeResponse.ok()).toBeTruthy();
  const before = await beforeResponse.json();

  const runResponse = await request.post("/run-instruction", {
    data: { instruction: "Check that page title contains Demo Target App.", targetUrl: "http://127.0.0.1:5173/" },
  });
  expect(runResponse.ok()).toBeTruthy();
  expect((await runResponse.json()).status).toBe("passed");

  const after = await (await request.get("/run-metrics")).json();
  expect(after.totalExecutions).toBe(before.totalExecutions + 1);
  expect(after.passedExecutions).toBe(before.passedExecutions + 1);
  expect(after.healedExecutions).toBe(before.healedExecutions);
});

test("dashboard cards update when a test completes", async ({ page }) => {
  await page.goto("http://127.0.0.1:5174/");
  const total = page.getByText("Total runs").locator("..").locator("strong");
  const before = Number(await total.textContent());
  await page.getByLabel("Instructions").fill("Check that page title contains Demo Target App.");
  await page.getByRole("button", { name: "Run test", exact: true }).click();
  await expect(total).toHaveText(String(before + 1), { timeout: 30000 });
});

test("suite reruns count as individual executions", async ({ request }) => {
  const before = await (await request.get("/run-metrics")).json();
  const createResponse = await request.post("/tests", {
    data: {
      name: `Metrics rerun ${Date.now()}`,
      instruction: "Check that page title contains Demo Target App.",
      targetUrl: "http://127.0.0.1:5173/",
    },
  });
  expect(createResponse.ok()).toBeTruthy();
  const saved = await createResponse.json();

  try {
    const response = await request.post("/run-test-suite", {
      data: { testIds: [saved.id], reruns: 3, targetUrl: "http://127.0.0.1:5173/" },
    });
    expect(response.ok()).toBeTruthy();
    expect((await response.json()).status).toBe("passed");

    const after = await (await request.get("/run-metrics")).json();
    expect(after.totalExecutions).toBe(before.totalExecutions + 3);
    expect(after.passedExecutions).toBe(before.passedExecutions + 3);
  } finally {
    await request.delete(`/tests/${saved.id}`);
  }
});

test("saved tests card reflects library changes", async ({ page, request }) => {
  await page.goto("http://127.0.0.1:5174/");
  const savedCount = page.getByText("Saved tests").locator("..").locator("strong");
  const before = Number(await savedCount.textContent());
  const createResponse = await request.post("/tests", {
    data: {
      name: `Metrics saved ${Date.now()}`,
      instruction: "Check that page title contains Demo Target App.",
      targetUrl: "http://127.0.0.1:5173/",
    },
  });
  expect(createResponse.ok()).toBeTruthy();
  const saved = await createResponse.json();

  try {
    await page.reload();
    await expect(savedCount).toHaveText(String(before + 1));
  } finally {
    await request.delete(`/tests/${saved.id}`);
  }
  await page.reload();
  await expect(savedCount).toHaveText(String(before));
});

test("run history heading uses the persistent execution total and refreshes", async ({ page, request }) => {
  const before = await (await request.get("/run-metrics")).json();
  await page.goto("http://127.0.0.1:5174/");
  await page.getByRole("button", { name: "Run History" }).click();
  const description = page.locator(".page-header p").last();
  await expect(description).toContainText(`${before.totalExecutions} recorded executions`);

  const runResponse = await request.post("/run-instruction", {
    data: { instruction: "Check that page title contains Demo Target App.", targetUrl: "http://127.0.0.1:5173/" },
  });
  expect(runResponse.ok()).toBeTruthy();
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(description).toContainText(`${before.totalExecutions + 1} recorded executions`);
});
