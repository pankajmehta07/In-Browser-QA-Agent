import { expect, test } from "@playwright/test";

test("reports service health", async ({ request }) => {
  const response = await request.get("/health");

  expect(response.ok()).toBeTruthy();
  expect(await response.json()).toEqual({
    ok: true,
    service: "in-browser-qa-agent-server",
  });
});

test("keeps the local API unavailable to other browser origins", async ({ request }) => {
  const rejected = await request.get("/health", { headers: { Origin: "https://untrusted.example" } });
  expect(rejected.status()).toBe(403);
  expect(await rejected.json()).toMatchObject({ code: "ORIGIN_NOT_ALLOWED" });

  const allowed = await request.get("/health", { headers: { Origin: "http://127.0.0.1:5174" } });
  expect(allowed.ok()).toBeTruthy();
});

test("requires a ready profile before an authenticated run", async ({ request }) => {
  const targetUrl = "https://no-saved-profile.example/";
  const status = await request.get(`/auth-session?targetUrl=${encodeURIComponent(targetUrl)}`);
  expect(await status.json()).toMatchObject({ available: false, origin: "https://no-saved-profile.example" });

  const response = await request.post("/run-instruction", {
    data: { instruction: "Check that Dashboard is visible.", targetUrl, useSavedSession: true },
  });
  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({ code: "AUTH_SESSION_NOT_FOUND" });
});

test("rejects a missing instruction", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: { variant: "original", reruns: 1 },
  });

  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({
    status: "failed",
    code: "INSTRUCTION_REQUIRED",
    errorMessage: "instruction is required",
    details: { field: "instruction" },
  });
});

test("rejects an invalid website URL before browser execution", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: { instruction: "Go to Login.", targetUrl: "file:///private/page.html" },
  });

  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({
    status: "failed",
    code: "INVALID_TARGET_URL",
    details: { field: "targetUrl" },
  });
});

test("runs a scenario against a supplied website URL", async ({ request }) => {
  const targetUrl = "http://127.0.0.1:5173/custom-path";
  const response = await request.post("/run-instruction", {
    data: {
      instruction: "Check that page title contains Demo Target App.\nGo to Login.\nCheck that Login is visible.",
      targetUrl,
      reruns: 1,
    },
  });

  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  expect(result).toMatchObject({
    status: "passed",
    targetUrl,
  });
  expect(result.generatedSteps[0]).toEqual({ action: "check_page_title", value: "Demo Target App" });
});

test("rejects unsupported instruction grammar before browser execution", async ({
  request,
}) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: "Make the application perfect.",
      variant: "original",
      reruns: 1,
    },
  });

  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({
    status: "failed",
    code: "UNSUPPORTED_INSTRUCTION",
    errorMessage: expect.stringContaining("Unsupported instruction line"),
  });
});

test("returns structured JSON for a malformed request body", async ({
  request,
}) => {
  const response = await request.post("/run-instruction", {
    headers: { "content-type": "application/json" },
    data: '{"instruction":',
  });

  expect(response.status()).toBe(400);
  expect(await response.json()).toEqual({
    status: "failed",
    code: "INVALID_JSON",
    errorMessage: "Request body must contain valid JSON.",
  });
});

test("returns structured 404 errors for missing resources", async ({
  request,
}) => {
  const runResponse = await request.get("/runs/missing-run");
  expect(runResponse.status()).toBe(404);
  expect(await runResponse.json()).toMatchObject({
    status: "failed",
    code: "RUN_NOT_FOUND",
    details: { runId: "missing-run" },
  });

  const testResponse = await request.delete("/tests/missing-test");
  expect(testResponse.status()).toBe(404);
  expect(await testResponse.json()).toMatchObject({
    status: "failed",
    code: "TEST_NOT_FOUND",
    details: { testId: "missing-test" },
  });
});

test("returns structured JSON for an unknown endpoint", async ({ request }) => {
  const response = await request.get("/unknown-endpoint");

  expect(response.status()).toBe(404);
  expect(await response.json()).toEqual({
    status: "failed",
    code: "ENDPOINT_NOT_FOUND",
    errorMessage: "API endpoint not found",
    details: {
      method: "GET",
      path: "/unknown-endpoint",
    },
  });
});

test("validates approval decisions before saving them", async ({ request }) => {
  const response = await request.post("/approvals", {
    data: {
      runId: "run-id",
      stepName: "Click Login",
      decision: "maybe",
    },
  });

  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({
    status: "failed",
    code: "INVALID_APPROVAL_DECISION",
  });
});

test("rejects duplicate saved-test names as a conflict", async ({ request }) => {
  const name = `Duplicate name ${Date.now()}`;
  const testData = {
    name,
    instruction: "Go to Login.",
    variant: "original",
    reruns: 1,
  };
  const createResponse = await request.post("/tests", { data: testData });

  expect(createResponse.ok()).toBeTruthy();
  const savedTest = await createResponse.json();

  try {
    const duplicateResponse = await request.post("/tests", {
      data: { ...testData, name: name.toUpperCase() },
    });

    expect(duplicateResponse.status()).toBe(409);
    expect(await duplicateResponse.json()).toMatchObject({
      status: "failed",
      code: "TEST_NAME_CONFLICT",
      details: { testId: savedTest.id, name },
    });
  } finally {
    await request.delete(`/tests/${savedTest.id}`);
  }
});

test("records a failed assertion and exposes its screenshot", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: `Go to Login.
Check that Impossible heading is visible.`,
      variant: "original",
      reruns: 1,
    },
  });

  expect(response.ok()).toBeTruthy();

  const result = await response.json();
  expect(result.status).toBe("failed");
  expect(result.errorMessage).toContain("Impossible heading");
  expect(result.errorMessage).toContain("visible");
  expect(result.steps.at(-1)).toMatchObject({ status: "failed" });
  expect(result.screenshot.urlPath).toMatch(/^\/screenshots\/.+\.png$/);

  const screenshotResponse = await request.get(result.screenshot.urlPath);
  expect(screenshotResponse.ok()).toBeTruthy();
  expect(screenshotResponse.headers()["content-type"]).toBe("image/png");
});

test("saves, runs, and deletes a named test", async ({ request }) => {
  const name = `Integration test ${Date.now()}`;
  const targetUrl = "http://127.0.0.1:5173/custom-path";
  const createResponse = await request.post("/tests", {
    data: {
      name,
      instruction: `Go to Login.
Type user@example.com into Email.
Type password123 into Password.
Click Login.
Check that Dashboard is visible.`,
      variant: "original",
      reruns: 1,
      targetUrl,
    },
  });

  expect(createResponse.ok()).toBeTruthy();
  const savedTest = await createResponse.json();
  expect(savedTest.targetUrl).toBe(targetUrl);

  try {
    const listResponse = await request.get("/tests");
    expect(listResponse.ok()).toBeTruthy();
    expect((await listResponse.json()).some((item) => item.id === savedTest.id)).toBe(true);

    const suiteResponse = await request.post("/run-test-suite", {
      data: {
        testIds: [savedTest.id],
        variant: "original",
        reruns: 1,
      },
    });

    expect(suiteResponse.ok()).toBeTruthy();
    expect(await suiteResponse.json()).toMatchObject({
      status: "passed",
      type: "suite",
      testCount: 1,
      passedCount: 1,
      failedCount: 0,
      tests: [{ targetUrl }],
    });
  } finally {
    const deleteResponse = await request.delete(`/tests/${savedTest.id}`);
    expect(deleteResponse.ok()).toBeTruthy();
  }
});
