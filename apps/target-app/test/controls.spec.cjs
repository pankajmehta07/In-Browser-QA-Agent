const { expect, test } = require("@playwright/test");

async function signIn(page) {
  await page.goto("/");
  await page.getByLabel("Password", { exact: true }).fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
}

function nav(page, name) {
  return page.getByRole("navigation", { name: "Main navigation" })
    .getByRole("button", { name, exact: true });
}

test("login rejects unknown members and wrong passwords, and logout clears the session", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Password", { exact: true }).fill("wrong-password");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("demo password");
  await page.getByLabel("Email", { exact: true }).fill("unknown@example.com");
  await page.getByLabel("Password", { exact: true }).fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("existing workspace member");
  await page.getByLabel("Email", { exact: true }).fill("user@example.com");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(nav(page, "Tasks")).toBeVisible();
  await page.getByRole("button", { name: "Log out", exact: true }).click();
  await page.reload();
  await expect(page.getByRole("heading", { name: "Login", exact: true })).toBeVisible();
});

test("task dropdowns and due dates support creation, editing, filtering and deletion", async ({ page }) => {
  await signIn(page);
  await nav(page, "Tasks").click();
  await page.getByRole("button", { name: "Add Task", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: "Add Task", exact: true }).click();
  expect(await dialog.getByLabel("Task Name").evaluate((input) => input.validity.valueMissing)).toBe(true);
  await dialog.getByLabel("Task Name").fill("Release verification");
  await dialog.getByLabel("Project", { exact: true }).selectOption({ label: "Accessibility Review" });
  await dialog.getByLabel("Assignee").selectOption({ label: "Maya Chen" });
  await dialog.getByLabel("Priority").selectOption("Critical");
  await dialog.getByLabel("Status").selectOption("In progress");
  await expect(dialog.getByLabel("Due date")).toHaveAttribute("type", "date");
  await dialog.getByLabel("Due date").fill("2027-01-15");
  await dialog.getByRole("button", { name: "Add Task", exact: true }).click();
  const row = page.locator(".task-row").filter({ hasText: "Release verification" });
  await expect(row).toContainText("Due 2027-01-15");
  await row.getByRole("button", { name: "Edit task Release verification" }).click();
  await expect(dialog.getByLabel("Due date")).toHaveValue("2027-01-15");
  await dialog.getByLabel("Due date").fill("2027-02-20");
  await dialog.getByRole("button", { name: "Save Task" }).click();
  await page.reload();
  await nav(page, "Tasks").click();
  await expect(row).toContainText("Due 2027-02-20");
  await page.getByLabel("Filter tasks by project").selectOption({ label: "QA Agent MVP" });
  await expect(row).toHaveCount(0);
  await page.getByLabel("Filter tasks by project").selectOption("all");
  await row.getByRole("checkbox").check();
  await expect(row).toContainText("Done");
  page.once("dialog", (confirmation) => confirmation.accept());
  await row.getByRole("button", { name: "Delete task Release verification" }).click();
  await expect(row).toHaveCount(0);
});

test("project deletion can be denied and removes dependent tasks only after confirmation", async ({ page }) => {
  await signIn(page);
  await nav(page, "Projects").click();
  const remove = page.getByRole("button", { name: "Delete QA Agent MVP", exact: true });
  page.once("dialog", (dialog) => dialog.dismiss());
  await remove.click();
  await expect(page.getByRole("heading", { name: "QA Agent MVP", exact: true })).toBeVisible();
  page.once("dialog", (dialog) => {
    expect(dialog.message()).toBe("Delete QA Agent MVP and its tasks?");
    return dialog.accept();
  });
  await remove.click();
  await expect(page.getByRole("heading", { name: "QA Agent MVP", exact: true })).toHaveCount(0);
  await nav(page, "Tasks").click();
  await expect(page.getByText("Review selector recovery", { exact: true })).toHaveCount(0);
  await expect(page.getByText("Audit dashboard contrast", { exact: true })).toBeVisible();
});

test("project filters and global search match actual saved records", async ({ page }) => {
  await signIn(page);
  await nav(page, "Projects").click();
  await page.getByLabel("Filter projects by status").selectOption("Complete");
  await expect(page.locator(".project-card")).toHaveCount(1);
  await expect(page.locator(".project-card")).toContainText("Checkout Redesign");
  await page.getByLabel("Filter projects by status").selectOption("All statuses");
  await page.getByLabel("Search workspace").fill("Accessibility");
  await expect(page.locator(".project-card")).toHaveCount(1);
  await expect(page.locator(".project-card")).toContainText("Accessibility Review");
});

test("projects have native owner options and persist edited names and progress", async ({ page }) => {
  await signIn(page);
  await nav(page, "Projects").click();
  await page.getByRole("button", { name: "Create Project", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Project Name").fill("QA release");
  await expect(dialog.getByLabel("Project Owner")).toHaveJSProperty("tagName", "SELECT");
  await dialog.getByLabel("Project Owner").selectOption("Alice Johnson");
  await dialog.getByLabel("Status").selectOption("Not Started");
  await expect(dialog.getByLabel("Progress (%)")).toBeDisabled();
  await expect(dialog.getByLabel("Progress (%)")).toHaveValue("0");
  await dialog.getByRole("button", { name: "Create Project", exact: true }).click();
  await page.getByRole("button", { name: "Edit QA release", exact: true }).click();
  await dialog.getByLabel("Project Name").fill("QA release verified");
  await dialog.getByLabel("Status").selectOption("Complete");
  await dialog.getByRole("button", { name: "Save Project", exact: true }).click();
  await page.reload();
  await nav(page, "Projects").click();
  const card = page.locator(".project-card").filter({ hasText: "QA release verified" });
  await expect(card).toContainText("Alice Johnson");
  await expect(card).toContainText("100%");
  await expect(card).toContainText("Complete");
});

for (const [random, expected] of [[0.9, "Login"], [0.1, "Delete"]]) {
  test(`flaky fixture deliberately exposes the ${expected} control`, async ({ page }) => {
    await page.addInitScript((value) => { Math.random = () => value; }, random);
    await page.goto("/?variant=flaky");
    await page.getByLabel("Password").fill("password123");
    await page.getByRole("button", { name: expected, exact: true }).click();
    if (expected === "Login") {
      await expect(nav(page, "Tasks")).toBeVisible();
    } else {
      await expect(page.getByRole("heading", { name: "Login", exact: true })).toBeVisible();
      await expect(nav(page, "Tasks")).toHaveCount(0);
    }
  });
}

test("member updates preserve references, reject duplicate emails and allow removal", async ({ page }) => {
  await signIn(page);
  await nav(page, "Users").click();
  await page.getByRole("button", { name: "Edit Maya Chen", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("Name", { exact: true }).fill("Maya QA");
  await dialog.getByRole("button", { name: "Save Member" }).click();
  await nav(page, "Projects").click();
  await expect(page.locator(".project-card").filter({ hasText: "Accessibility Review" })).toContainText("Maya QA");
  await nav(page, "Users").click();
  await page.getByRole("button", { name: "Add User", exact: true }).click();
  await dialog.getByLabel("Name", { exact: true }).fill("Duplicate Member");
  await dialog.getByLabel("User Email").fill("maya@example.com");
  await dialog.getByRole("button", { name: "Add User", exact: true }).click();
  await expect(dialog).toBeVisible();
  await expect(page.getByRole("status")).toContainText("already belongs");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
  page.once("dialog", (confirmation) => confirmation.accept());
  await page.getByRole("button", { name: "Remove Maya QA", exact: true }).click();
  await expect(page.getByText("Maya QA", { exact: true })).toHaveCount(0);
});

test("Billing and QA Playground remain interactive", async ({ page }) => {
  await signIn(page);
  await nav(page, "Billing").click();
  await page.getByRole("button", { name: "Update Plan" }).click();
  await expect(page.getByRole("heading", { name: "Business", exact: true })).toBeVisible();
  await nav(page, "QA Playground").click();
  await page.getByLabel("Scenario Name").fill("Regression check");
  await page.getByLabel("Priority").selectOption("Critical");
  await page.getByLabel("Requires approval").check();
  await page.getByRole("button", { name: "Increment counter" }).click();
  await expect(page.getByLabel("Counter value")).toHaveText("1");
  await page.getByRole("button", { name: "Hover target" }).hover();
  await expect(page.getByLabel("Hover result")).toHaveText("Hover detected");
  await expect(page.getByRole("button", { name: "Archive scenario" })).toBeDisabled();
});

test("changed DOM uses alternate labels and ids without losing workflows", async ({ page }) => {
  await page.goto("/?variant=changed");
  await page.getByLabel("Work Email").fill("user@example.com");
  await page.getByLabel("Password").fill("password123");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await nav(page, "Projects").click();
  await page.getByRole("button", { name: "New Project", exact: true }).click();
  await page.getByRole("dialog").getByLabel("Project Name").fill("Changed DOM project");
  await page.getByRole("dialog").getByRole("button", { name: "New Project", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Changed DOM project" })).toBeVisible();
  await nav(page, "Billing").click();
  await expect(page.getByRole("heading", { name: "Billing", exact: true })).toBeAttached();
});

for (const width of [375, 1440]) {
  test(`dialog keyboard focus and layout work at ${width}px`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 900 });
    await signIn(page);
    if (width < 780) await page.getByRole("button", { name: "Open navigation" }).click();
    await nav(page, "Tasks").click();
    const trigger = page.getByRole("button", { name: "Add Task", exact: true });
    await trigger.click();
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByLabel("Task Name")).toBeFocused();
    await page.keyboard.press("Shift+Tab");
    expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true);
    await dialog.getByRole("button", { name: "Add Task", exact: true }).focus();
    await page.keyboard.press("Tab");
    expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true);
    await page.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("tasks-dark.png"), fullPage: true });
    await page.getByRole("button", { name: "Switch to light mode" }).click();
    await page.screenshot({ path: testInfo.outputPath("tasks-light.png"), fullPage: true });
    await trigger.click();
    const bounds = await dialog.boundingBox();
    expect(bounds.x).toBeGreaterThanOrEqual(0);
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width);
    await page.screenshot({ path: testInfo.outputPath("task-dialog-light.png"), fullPage: true });
  });
}

for (const width of [375, 1024, 1440]) {
  test(`workspace views fit the viewport at ${width}px`, async ({ page }, testInfo) => {
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.setViewportSize({ width, height: 900 });
    await signIn(page);
    for (const name of ["Dashboard", "Projects", "Users", "Settings", "Profile", "Billing", "QA Playground"]) {
      if (width < 780) await page.getByRole("button", { name: "Open navigation" }).click();
      await nav(page, name).click();
      await expect(page.getByRole("heading", { name, exact: true })).toBeAttached();
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), name).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`${name.toLowerCase().replaceAll(" ", "-")}.png`), fullPage: true });
    }
    expect(errors).toEqual([]);
  });
}
