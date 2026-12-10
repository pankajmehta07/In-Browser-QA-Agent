import { expect, test } from "@playwright/test";

const completeActionScenario = `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Check that Login is enabled.
Click Login.
Check that Dashboard is visible.
Go to QA Playground.
Clear Scenario Name.
Type Checkout regression into Scenario Name.
Check that Scenario Name equals Checkout regression.
Select Critical from Priority.
Check Requires approval.
Check that Requires approval is checked.
Uncheck Requires approval.
Check that Requires approval is unchecked.
Type Validate the checkout flow into Test Notes.
Press End in Test Notes.
Check that Test Notes contains checkout flow.
Hover over Hover target.
Wait for Hover detected.
Check that Hover detected is visible.
Double click Increment counter.
Check that Counter value has text 2.
Check that Archive scenario is disabled.
Check that Missing panel is hidden.`;

test("executes every supported action through the REST API", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: completeActionScenario,
      variant: "original",
      reruns: 1,
    },
  });

  expect(response.ok()).toBeTruthy();

  const result = await response.json();
  const generatedActions = result.generatedSteps.map((step) => step.action);

  expect(result.status, result.errorMessage).toBe("passed");
  expect(result.parser).toMatchObject({ source: "rule_based" });
  expect(result.steps).toHaveLength(result.generatedSteps.length);
  expect(result.steps.every((step) => step.status === "passed")).toBeTruthy();
  expect(new Set(generatedActions)).toEqual(
    new Set([
      "goto",
      "type",
      "clear",
      "click",
      "double_click",
      "select",
      "check",
      "uncheck",
      "press",
      "hover",
      "wait_for",
      "check_visible",
      "check_hidden",
      "check_contains",
      "check_text",
      "check_value",
      "check_enabled",
      "check_disabled",
      "check_checked",
      "check_unchecked",
    ]),
  );
  expect(result.savedRunId).toEqual(expect.any(String));
});
