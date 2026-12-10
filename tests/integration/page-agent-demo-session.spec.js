import { expect, test } from "@playwright/test";

test("demo login survives a fresh page and clears on logout", async ({ page }) => {
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_TARGET_PORT || 5173}/`);
  await page.getByLabel("Password", { exact: true }).fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await page.getByRole("button", { name: "Projects", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Projects", exact: true })).toBeVisible();
  await page.reload();
  await expect(page.getByRole("button", { name: "Projects", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Log out" }).click();
  await page.reload();
  await expect(page.getByRole("button", { name: "Login", exact: true })).toBeVisible();
});

test("saved signed-out test ignores the dashboard's global session toggle", async ({ page }) => {
  const saved = { id: "signed-out", revision: 1, name: "Login rejection", targetUrl: "http://127.0.0.1:5173/",
    useSavedSession: false, instruction: "Click Login.", plan: { prerequisites: [], variables: [] } };
  let runInput = null;
  await page.route(/\/auth-session\?/, route => route.fulfill({ json: { available: true } }));
  await page.route(/\/tests(?:\?|$)/, route => route.fulfill({ json: [saved] }));
  await page.route(/\/jobs(?:\/|$)/, route => {
    if (route.request().method() === "POST") runInput = route.request().postDataJSON();
    return route.fulfill({ json: { id: "session-test", status: "completed", result: { status: "passed", steps: [] } } });
  });
  await page.goto(`http://127.0.0.1:${process.env.QA_TEST_DASHBOARD_PORT || 5174}/`);
  await page.getByRole("checkbox", { name: "Use saved session", exact: true }).check();
  await page.getByRole("button", { name: "Test Library", exact: false }).first().click();
  await page.getByRole("button", { name: "Run", exact: true }).click();
  await expect.poll(() => runInput).not.toBeNull();
  expect(runInput.input.useSavedSession).toBe(false);
});
