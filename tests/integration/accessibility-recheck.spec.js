import { expect, test } from "@playwright/test";

test("accessibility rechecks run in a browser context that supports axe", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: 'Check that accessibility issue "A nonexistent audit rule" is absent.',
      targetUrl: "http://127.0.0.1:5173/",
    },
  });

  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  expect(result.status, result.errorMessage).toBe("passed");
  expect(result.steps[0].status).toBe("passed");
});
