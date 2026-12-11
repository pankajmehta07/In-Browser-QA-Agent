import { expect, test } from "@playwright/test";

for (const variant of ["original", "changed"]) {
test(`creates a project from the same instructions on ${variant} DOM`, async ({ request }) => {
  const instruction = `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Check that Dashboard is visible.
Click Projects.
Click Create Project.
Type New_Project into Project Name.
Click Create Project.
Check that New_Project is visible.`;

  const response = await request.post("/run-instruction", {
    data: { instruction, targetUrl: "http://127.0.0.1:5173/", variant },
  });
  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  expect(result.status, result.errorMessage).toBe("passed");
  expect(result.steps.filter((step) => step.name === "Click Create Project")).toHaveLength(2);
  expect(result.steps.at(-1)).toMatchObject({ name: "Check New_Project is visible", status: "passed" });
});
}
