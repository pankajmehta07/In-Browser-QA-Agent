const { expect, test } = require("@playwright/test");
test.use({ launchOptions: { args: [
  "--host-resolver-rules=MAP target-app 127.0.0.1", "--no-proxy-server",
] } });

async function exerciseCreation(page) {
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.getByLabel("Password", { exact: true }).fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  const nav = name => page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name, exact: true });
  await nav("Users").click();
  await page.getByRole("button", { name: "Add User", exact: true }).click();
  let dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("HTTP QA Member");
  await dialog.getByLabel("User Email", { exact: true }).fill("http-qa@example.com");
  await dialog.getByRole("button", { name: "Add User", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.getByText("HTTP QA Member", { exact: true })).toBeVisible();
  await nav("Projects").click();
  await page.getByRole("button", { name: "Create Project", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Project Name").fill("HTTP QA Project");
  await dialog.getByRole("button", { name: "Create Project", exact: true }).click();
  await expect(page.getByRole("heading", { name: "HTTP QA Project", exact: true })).toBeVisible();
  await nav("Tasks").click();
  await page.getByRole("button", { name: "Add Task", exact: true }).click();
  dialog = page.getByRole("dialog");
  await dialog.getByLabel("Task Name").fill("HTTP QA Task");
  await dialog.getByRole("button", { name: "Add Task", exact: true }).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator(".task-row").filter({ hasText: "HTTP QA Task" })).toBeVisible();
  const records = await page.evaluate(() => ({
    users: JSON.parse(localStorage.getItem("acme-users")),
    projects: JSON.parse(localStorage.getItem("acme-projects")),
    tasks: JSON.parse(localStorage.getItem("acme-tasks")),
    activity: JSON.parse(localStorage.getItem("acme-activity")),
  }));
  expect(records.users.some(user => user.email === "http-qa@example.com")).toBe(true);
  const ids = [records.projects.find(row => row.name === "HTTP QA Project").id,
    records.tasks.find(row => row.name === "HTTP QA Task").id, ...records.activity.map(row => row.id)];
  expect(ids.every(id => typeof id === "string" && id.length > 0)).toBe(true);
  expect(new Set(ids).size).toBe(ids.length);
  expect(records.activity.length).toBeGreaterThanOrEqual(3);
  await page.reload();
  await nav("Users").click();
  await expect(page.getByText("HTTP QA Member", { exact: true })).toBeVisible();
  expect(errors).toEqual([]);
}

test("Docker-style HTTP supports Add User, projects, tasks and activity without randomUUID", async ({ page, baseURL }) => {
  const address = new URL(baseURL);
  address.hostname = "target-app";
  await page.goto(address.href);
  expect(await page.evaluate(() => window.isSecureContext)).toBe(false);
  expect(await page.evaluate(() => typeof window.crypto?.randomUUID)).toBe("undefined");
  await exerciseCreation(page);
});

test("UI record IDs remain distinct when Web Crypto is entirely unavailable", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, "crypto", { value: undefined, configurable: true });
    Math.random = () => 0;
    Date.now = () => 123456;
  });
  await page.goto("/");
  await exerciseCreation(page);
});
