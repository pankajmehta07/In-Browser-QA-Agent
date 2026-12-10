import { expect, test } from "@playwright/test";

const targetUrl = "http://127.0.0.1:5173/";

async function signIn(page, email) {
  await page.goto(targetUrl);
  await page.evaluate(() => localStorage.clear());
  await page.reload();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill("password123");
  await page.getByRole("button", { name: "Login", exact: true }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
}

test("Admin can manage projects, members, and task assignments", async ({ page }) => {
  await signIn(page, "user@example.com");
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await expect(page.getByRole("button", { name: "Create Project" })).toBeVisible();
  await nav.getByRole("button", { name: "Projects" }).click();
  await expect(page.getByRole("button", { name: "Edit QA Agent MVP" })).toBeVisible();
  await nav.getByRole("button", { name: "Users" }).click();
  await expect(page.getByRole("button", { name: "Add User" })).toBeVisible();
  await nav.getByRole("button", { name: "Tasks" }).click();
  await page.getByRole("button", { name: "Add Task" }).click();
  await expect(page.locator("#task-assignee option", { hasText: "Alice Johnson" })).toHaveCount(1);
});

for (const [role, email] of [
  ["Developer", "ramesh@example.com"],
  ["QA Engineer", "maya@example.com"],
  ["Designer", "jordan@example.com"],
]) {
  test(`${role} can edit tasks but cannot manage projects, members, or assign Admin`, async ({ page }) => {
    await signIn(page, email);
    const nav = page.getByRole("navigation", { name: "Main navigation" });
    await expect(page.getByRole("button", { name: "Create Project" })).toHaveCount(0);
    await nav.getByRole("button", { name: "Projects" }).click();
    await expect(page.getByRole("button", { name: "Edit QA Agent MVP" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Delete QA Agent MVP" })).toHaveCount(0);
    await nav.getByRole("button", { name: "Users" }).click();
    await expect(page.getByRole("button", { name: "Add User" })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Edit Alice Johnson" })).toHaveCount(0);
    await nav.getByRole("button", { name: "Tasks" }).click();
    await expect(page.getByRole("button", { name: "Edit task Review selector recovery" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Delete task Review selector recovery" })).toHaveCount(0);
    await page.getByRole("button", { name: "Edit task Review selector recovery" }).click();
    await expect(page.locator("#task-assignee")).toHaveValue("Neev Badu");
    await expect(page.locator('#task-assignee option[value="Neev Badu"]')).toBeDisabled();
    await page.getByRole("dialog").getByRole("button", { name: "Save Task" }).click();
    const savedAssignee = await page.evaluate(() =>
      JSON.parse(localStorage.getItem("acme-tasks")).find(
        (task) => task.id === "task-1",
      )?.assignee,
    );
    expect(savedAssignee).toBe("Neev Badu");
    await page.getByRole("button", { name: "Add Task" }).click();
    const assignee = page.locator("#task-assignee");
    await expect(assignee.locator("option", { hasText: "Alice Johnson" })).toHaveCount(0);
    await expect(assignee.locator("option", { hasText: "Neev Badu" })).toHaveCount(0);
    await assignee.selectOption({ label: "Maya Chen" });
    await page.locator("#task-name").fill(`${role} task`);
    await page.getByRole("dialog").getByRole("button", { name: "Add Task" }).click();
    await expect(page.getByText(`${role} task`)).toBeVisible();
  });
}
