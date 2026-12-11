import { expect, test } from "@playwright/test";

test("saved visual tests establish a baseline and compare later runs", async ({ request }) => {
  const targetUrl = "http://127.0.0.1:5173/";
  const instruction = "Check that page title contains Demo Target App.";
  const created = await request.post("/tests", {
    data: {
      name: `Visual baseline ${Date.now()}`,
      instruction,
      targetUrl,
      requirementId: "QA-VISUAL-1",
      visual: true,
    },
  });
  expect(created.ok()).toBeTruthy();
  const savedTest = await created.json();
  expect(savedTest).toMatchObject({ requirementId: "QA-VISUAL-1", visual: true });

  try {
    const body = { instruction, targetUrl, visualTestId: savedTest.id };
    const first = await request.post("/run-instruction", { data: body });
    expect(first.ok()).toBeTruthy();
    const baselineRun = await first.json();
    expect(baselineRun.status).toBe("passed");
    expect(baselineRun.visual.status).toBe("baseline_created");

    const second = await request.post("/run-instruction", { data: body });
    expect(second.ok()).toBeTruthy();
    const comparisonRun = await second.json();
    expect(comparisonRun.status).toBe("passed");
    expect(comparisonRun.visual.status).toBe("matched");

    const diff = await request.get(comparisonRun.visual.diffUrl);
    expect(diff.ok()).toBeTruthy();
    expect(diff.headers()["content-type"]).toContain("image/png");
  } finally {
    await request.delete(`/tests/${savedTest.id}`);
  }
});

test("visual checks reject an unrelated saved test", async ({ request }) => {
  const response = await request.post("/run-instruction", {
    data: {
      instruction: "Check that page title contains Demo Target App.",
      targetUrl: "http://127.0.0.1:5173/",
      visualTestId: "00000000-0000-0000-0000-000000000000",
    },
  });
  expect(response.status()).toBe(400);
  expect(await response.json()).toMatchObject({ code: "INVALID_VISUAL_TEST" });
});
