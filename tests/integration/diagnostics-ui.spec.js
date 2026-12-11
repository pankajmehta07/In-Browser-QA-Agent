import { expect, test } from "@playwright/test";

test("finding recheck diagnostics separate the actual finding from snapshot hints", async ({ page }) => {
  await page.route("**/runs/diagnostics-saved/explain", (route) => route.fulfill({ status: 200, contentType: "application/json",
    body: JSON.stringify({ whatHappened: "The image check failed.", possibleCause: "An image may lack alt text.", nextCheck: "Inspect the image markup.", suggestedFix: "Add a meaningful text alternative." }) }));
  await page.route("**/jobs", (route) => route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({ id: "diagnostics-mock", kind: "run", status: "completed", result: {
      status: "failed",
      savedRunId: "diagnostics-saved",
      targetUrl: "https://example.com/e-resources",
      durationMs: 1000,
      steps: [{ name: "Check that every image has alternative text", status: "failed", durationMs: 1000 }],
      rootCause: {
        title: "Finding still present",
        summary: "Images must have alternative text was detected on /e-resources.",
        likelyCause: "An image on this page lacks a usable text alternative.",
        recommendation: "Add meaningful alt text to the affected image.",
        expectedResult: "Informative images have meaningful alternative text.",
        evidence: 'img[decoding="async"] on https://example.com/e-resources.',
      },
      accessibilityAudit: {
        status: "warning",
        issueCount: 1,
        warningCount: 0,
        issues: [{ rule: "missing_accessible_name", message: "textbox has no accessible name.", selector: "input" }],
        warnings: [],
      },
    } }),
  }));
  await page.goto("http://127.0.0.1:5174/");
  await page.getByLabel("Instructions").fill("Check that every image has alternative text.");
  await page.getByRole("button", { name: "Run test", exact: true }).click();

  const inspector = page.locator(".result-panel");
  await expect(inspector).toContainText("Expected result");
  await expect(inspector).toContainText("Informative images have meaningful alternative text.");
  await expect(inspector).toContainText("Page element check");
  await expect(inspector).not.toContainText("generic_selector");
  await inspector.getByRole("button", { name: "Explain failure" }).click();
  await expect(inspector).toContainText("Inspect the image markup.");
});
