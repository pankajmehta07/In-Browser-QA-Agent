import { expect, test } from "@playwright/test";

test("heals Login to Sign In on the changed DOM", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Check that Dashboard is visible.`,
      variant: "changed",
      reruns: 1,
    },
  });

  expect(response.ok()).toBeTruthy();

  const result = await response.json();
  const healedStep = result.steps.find((step) => step.name === "Click Login");

  expect(result.status).toBe("passed");
  expect(healedStep.wasHealed).toBe(true);
  expect(healedStep.oldSelector).toContain('name="Login"');
  expect(healedStep.newSelector).toContain('name="Sign In"');
  expect(healedStep.confidence).toBeGreaterThanOrEqual(0.8);
  expect([
    "approved_memory",
    "accessibility_text_similarity",
  ]).toContain(healedStep.resolutionStrategy);
});

for (const variant of ["original", "changed"]) {
test(`covers field, layout, and Settings changes on ${variant} DOM`, async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Go to Projects.
Check that Projects is visible.
Click Settings.
Check that Settings is visible.`,
      variant,
      reruns: 1,
    },
  });

  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  expect(result.status).toBe("passed");
  const emailStep = result.steps.find((step) => step.name === "Type into Email");
  const settingsStep = result.steps.find((step) => step.name === "Click Settings");
  expect(emailStep.wasHealed).toBe(variant === "changed");
  expect(settingsStep.wasHealed).toBe(variant === "changed");
  if (variant === "changed") {
    expect(emailStep.resolutionStrategy).toBe("accessibility_field_name_similarity");
    expect(emailStep.newSelector).toContain('name="Work Email"');
    expect(settingsStep.newSelector).toContain('name="Settings & preferences"');
  }
});
}

test("heals the existing user and project action names on changed DOM", async ({ request }) => {
  for (const [section, action, field, expectedName] of [
    ["Users", "Add User", "User Email", "New User"],
    ["Projects", "Create Project", "Project Name", "New Project"],
  ]) {
    const response = await request.post("/run-instruction", {
      data: {
        instruction: `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Go to ${section}.
Click ${action}.
Check that ${field} is visible.`,
        variant: "changed",
        reruns: 1,
      },
    });
    expect(response.ok()).toBeTruthy();
    const result = await response.json();
    expect(result.status).toBe("passed");
    const actionStep = result.steps.find((step) => step.name === `Click ${action}`);
    expect(actionStep.wasHealed).toBe(true);
    expect(actionStep.newSelector).toContain(`name="${expectedName}"`);
  }
});

test("changed DOM reorders navigation without changing its accessible names", async ({ page }) => {
  await page.goto("http://127.0.0.1:5173/?variant=changed");
  await page.getByLabel("Password").fill("password123");
  await page.getByRole("button", { name: "Sign In" }).click();
  const labels = await page.getByRole("navigation", { name: "Main navigation" }).getByRole("button").allTextContents();
  expect(labels.slice(0, 5)).toEqual(["Dashboard", "Users", "Projects", "QA Playground", "Tasks"]);
});
