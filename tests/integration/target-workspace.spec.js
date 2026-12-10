import { expect, test } from "@playwright/test";

const targetUrl = "http://127.0.0.1:5173/";

async function signIn(page) {
  await page.goto(targetUrl);
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.getByLabel("Password").fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
}

test("DOM variant options are selectable with mouse and keyboard", async ({ page }) => {
  await signIn(page);
  const trigger = page.getByRole("button", { name: "DOM Variant" });
  await trigger.click();
  const options = page.getByRole("listbox", { name: "DOM Variant" });
  await expect(options.getByRole("option")).toHaveCount(3);
  await options.getByRole("option", { name: "Changed DOM" }).click();
  await expect(trigger).toContainText("Changed DOM");
  await expect(options).toHaveCount(0);

  await trigger.press("ArrowDown");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(trigger).toContainText("Flaky DOM");
  await trigger.click();
  await page.keyboard.press("Escape");
  await expect(options).toHaveCount(0);
});

test("projects, tasks, and members can be managed and survive reload", async ({ page }) => {
  await signIn(page);

  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name: "Projects" }).click();
  await page.getByRole("button", { name: "Create Project" }).first().click();
  const projectDialog = page.getByRole("dialog");
  await projectDialog.getByLabel("Project Name").fill("Release planning");
  await projectDialog.getByRole("button", { name: "Create Project" }).click();
  await expect(page.getByRole("heading", { name: "Release planning" })).toBeVisible();

  await page.getByRole("button", { name: "View tasks (0)" }).click();
  await page.getByRole("button", { name: "Add Task" }).click();
  const taskDialog = page.getByRole("dialog");
  await taskDialog.getByLabel("Task Name").fill("Review release checklist");
  await taskDialog.getByLabel("Priority").selectOption("High");
  await taskDialog.getByRole("button", { name: "Add Task" }).click();
  await expect(page.getByText("Review release checklist")).toBeVisible();
  await page.getByRole("checkbox", { name: "Complete Review release checklist" }).check();
  await expect(page.locator(".task-row .status-tag.done")).toBeVisible();

  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name: "Users" }).click();
  await page.getByRole("button", { name: "Add User" }).first().click();
  const memberDialog = page.getByRole("dialog");
  await memberDialog.getByLabel("Name", { exact: true }).fill("Sam Patel");
  await memberDialog.getByLabel("User Email").fill("sam@example.com");
  await memberDialog.getByRole("button", { name: "Add User" }).click();
  await expect(page.getByText("Sam Patel")).toBeVisible();
  await page.getByLabel("Search users").fill("Sam");
  await expect(page.getByText("1 of 5 people")).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name: "Projects" }).click();
  await expect(page.getByRole("heading", { name: "Release planning" })).toBeVisible();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name: "Users" }).click();
  await expect(page.getByText("Sam Patel")).toBeVisible();
});

test("preferences and profile are editable", async ({ page }) => {
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("button", { name: "Projects" }).click();
  const normalHeight = await page.locator(".project-card").first().evaluate((card) => card.getBoundingClientRect().height);
  await nav.getByRole("button", { name: "Settings" }).click();
  await expect(page.getByRole("textbox", { name: "Search workspace" })).toHaveCount(0);
  await expect(page.getByLabel("Email", { exact: true })).toHaveCount(0);
  await page.getByLabel("Compact view").check();
  await expect(page.locator(".compact-workspace")).toBeVisible();
  await expect(page.getByText("Changes save automatically in this browser.")).toBeVisible();
  await nav.getByRole("button", { name: "Projects" }).click();
  const compactHeight = await page.locator(".project-card").first().evaluate((card) => card.getBoundingClientRect().height);
  expect(compactHeight).toBeLessThan(normalHeight);
  await nav.getByRole("button", { name: "Profile" }).click();
  await expect(page.getByRole("textbox", { name: "Search workspace" })).toHaveCount(0);
  await page.getByLabel("Job Title").fill("Delivery Lead");
  await page.getByRole("button", { name: "Save Profile" }).click();
  await expect(page.getByText("Delivery Lead at Acme Inc.")).toBeVisible();
});

test("workspace preferences immediately control task visibility, order, and start page", async ({ page }) => {
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("button", { name: "Settings" }).click();
  await page.getByLabel("Task order").selectOption("priority");
  await page.getByLabel("Start page").selectOption("tasks");
  await nav.getByRole("button", { name: "Tasks" }).click();
  await expect(page.locator(".task-row strong")).toHaveText([
    "Review selector recovery",
    "Validate checkout flow",
    "Audit dashboard contrast",
  ]);

  await nav.getByRole("button", { name: "Settings" }).click();
  await page.getByLabel("Show completed tasks").uncheck();
  await nav.getByRole("button", { name: "Tasks" }).click();
  await expect(page.locator(".task-row strong")).toHaveText([
    "Review selector recovery",
    "Audit dashboard contrast",
  ]);

  await page.getByRole("button", { name: "Log out" }).click();
  await page.getByLabel("Password").fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Tasks" })).toBeVisible();
  await expect(page.getByLabel("Show completed tasks")).toHaveCount(0);
  await expect(page.locator(".task-row")).toHaveCount(2);
});

test("turning off deletion confirmation applies without a save step", async ({ page }) => {
  await signIn(page);
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("button", { name: "Settings" }).click();
  await page.getByLabel("Confirm deletions").uncheck();
  let dialogs = 0;
  page.on("dialog", (dialog) => {
    dialogs += 1;
    void dialog.dismiss();
  });
  await nav.getByRole("button", { name: "Projects" }).click();
  await page.getByRole("button", { name: "Delete Accessibility Review" }).click();
  await expect(page.getByRole("heading", { name: "Accessibility Review" })).toHaveCount(0);
  expect(dialogs).toBe(0);
});

test("project progress uses a slider and Complete locks it at 100%", async ({ page }) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button", { name: "Projects" }).click();
  await page.getByRole("button", { name: "Edit Accessibility Review" }).click();
  const dialog = page.getByRole("dialog");
  const slider = dialog.getByRole("slider", { name: "Progress (%)" });
  await expect(slider).toHaveValue("46");
  await slider.focus();
  await slider.press("ArrowRight");
  await expect(slider).toHaveValue("47");
  await expect(dialog.locator("output")).toHaveText("47%");
  await dialog.getByLabel("Status").selectOption("Complete");
  await expect(slider).toHaveValue("100");
  await expect(slider).toBeDisabled();
  await dialog.getByRole("button", { name: "Save Project" }).click();
  await expect(page.getByRole("article").filter({ hasText: "Accessibility Review" }).getByText("100%", { exact: true })).toBeVisible();
});
