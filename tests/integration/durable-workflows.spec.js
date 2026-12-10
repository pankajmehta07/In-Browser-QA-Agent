import { test, expect } from "@playwright/test";

async function waitForJob(request, id) {
  let job;
  await expect.poll(async () => {
    job = await (await request.get(`/jobs/${id}`)).json();
    return ["completed", "failed", "cancelled", "interrupted"].includes(job.status);
  }, { timeout: 45000 }).toBe(true);
  return job;
}

test("a saved revision executes through the durable runner and records evidence", async ({ request }) => {
  const created = await request.post("/tests", { data: {
    name: `Durable fixture ${Date.now()}`, targetUrl: "http://127.0.0.1:5173/",
    instruction: "Check that Login is visible.", variant: "original", reruns: 1,
  } });
  expect(created.ok()).toBeTruthy();
  const saved = await created.json();
  try {
    const submitted = await request.post("/jobs", { data: { kind: "run", input: { testId: saved.id }, requestKey: `fixture-${saved.id}` } });
    expect(submitted.status()).toBe(202);
    const job = await waitForJob(request, (await submitted.json()).id);
    expect(job.status, job.errorMessage).toBe("completed");
    expect(job.result.status, job.result.errorMessage).toBe("passed");
    expect(job.result.testRevision).toBe(1);
    expect(job.result.parser.source).toBe("saved_plan");
    expect(job.result.savedRunId).toBeTruthy();
    const duplicate = await request.post(`/tests/${saved.id}/duplicate`);
    expect(duplicate.status()).toBe(201);
    await request.delete(`/tests/${(await duplicate.json()).id}`);
  } finally { await request.delete(`/tests/${saved.id}`); }
});

test("scan jobs persist measured findings even without AI", async ({ request }) => {
  const submitted = await request.post("/jobs", { data: { kind: "scan", input: { targetUrl: "http://127.0.0.1:5173/", maxPages: 1, generateAi: false } } });
  expect(submitted.status()).toBe(202);
  const job = await waitForJob(request, (await submitted.json()).id);
  expect(job.status, job.errorMessage).toBe("completed");
  expect(job.result.conclusion.source).toBe("checks");
  expect(Array.isArray(job.result.recheckTestIds)).toBe(true);
  const library = await (await request.get("/tests")).json();
  for (const id of job.result.recheckTestIds) {
    const saved = library.find((item) => item.id === id);
    expect(saved?.sourceScanId).toBe(job.result.scan.id);
    expect(saved?.plan?.steps?.[0]?.action).toBe("check_finding");
    expect(saved?.targetUrl).toBeTruthy();
  }
  const restored = await request.get(`/scans/${job.result.scan.id}`);
  expect((await restored.json()).scan.id).toBe(job.result.scan.id);
});

test("a scheduled suite uses pinned test revisions after an edit", async ({ request }) => {
  const created = await request.post("/tests", { data: {
    name: `Pinned fixture ${Date.now()}`, targetUrl: "http://127.0.0.1:5173/",
    instruction: "Check that Login is visible.", variant: "original", reruns: 1,
  } });
  expect(created.ok()).toBeTruthy();
  const saved = await created.json();
  try {
    const scheduleResponse = await request.post("/schedules", { data: { name: "Pinned fixture", testIds: [saved.id], intervalMinutes: 60 } });
    expect(scheduleResponse.status()).toBe(201);
    const schedule = await scheduleResponse.json();
    try {
      expect(schedule.testRevisions[saved.id]).toBe(saved.revision);
      const edited = await request.put(`/tests/${saved.id}`, { data: { ...saved, instruction: "Check that Never There is visible.", expectedRevision: saved.revision } });
      expect(edited.ok()).toBeTruthy();
      const submitted = await request.post("/jobs", { data: { kind: "suite", input: { testIds: schedule.testIds, testRevisions: schedule.testRevisions } } });
      const job = await waitForJob(request, (await submitted.json()).id);
      expect(job.status, job.errorMessage).toBe("completed");
      expect(job.result.tests[0].status).toBe("passed");
      expect(job.result.tests[0].result.testRevision).toBe(saved.revision);
    } finally { await request.delete(`/schedules/${schedule.id}`); }
  } finally { await request.delete(`/tests/${saved.id}`); }
});
