import { expect, test } from "@playwright/test";

test("updates a saved test in place and rejects invalid edits", async ({ request }) => {
  const name = `Edit API ${Date.now()}`;
  const createdResponse = await request.post("/tests", {
    data: { name, instruction: "Go to Login.", targetUrl: "http://127.0.0.1:5173/" },
  });
  expect(createdResponse.ok()).toBeTruthy();
  const created = await createdResponse.json();

  try {
    const updatedResponse = await request.put(`/tests/${created.id}`, {
      data: { ...created, name: `${name} updated`, instruction: "Go to Projects.", reruns: 3 },
    });
    expect(updatedResponse.ok()).toBeTruthy();
    const updated = await updatedResponse.json();
    expect(updated).toMatchObject({ id: created.id, createdAt: created.createdAt, name: `${name} updated`, instruction: "Go to Projects.", reruns: 3 });
    expect(updated.updatedAt).not.toBe(created.updatedAt);
    const tests = await (await request.get("/tests")).json();
    expect(tests.filter((item) => item.id === created.id)).toHaveLength(1);

    const invalid = await request.put(`/tests/${created.id}`, {
      data: { ...updated, instruction: "Do something unsupported." },
    });
    expect(invalid.status()).toBe(400);
    const unchanged = (await (await request.get("/tests")).json()).find((item) => item.id === created.id);
    expect(unchanged.instruction).toBe("Go to Projects.");
    expect((await request.put("/tests/missing-test", { data: updated })).status()).toBe(404);

    const otherResponse = await request.post("/tests", { data: { name: `${name} other`, instruction: "Go to Login." } });
    const other = await otherResponse.json();
    try {
      const duplicate = await request.put(`/tests/${created.id}`, { data: { ...updated, name: other.name } });
      expect(duplicate.status()).toBe(409);
      expect((await (await request.get("/tests")).json()).find((item) => item.id === created.id).name).toBe(`${name} updated`);
    } finally {
      await request.delete(`/tests/${other.id}`);
    }
  } finally {
    await request.delete(`/tests/${created.id}`);
  }
});

test("edits a library test through the runner without creating another", async ({ page, request }) => {
  const name = `Edit UI ${Date.now()}`;
  const createdResponse = await request.post("/tests", {
    data: { name, instruction: "Go to Login.", targetUrl: "http://127.0.0.1:5173/" },
  });
  expect(createdResponse.ok()).toBeTruthy();
  const created = await createdResponse.json();

  try {
    await page.goto("http://127.0.0.1:5174/");
    await page.getByRole("button", { name: "Test Library" }).click();
    const row = page.locator(".test-row").filter({ hasText: name });
    await row.getByRole("button", { name: `Edit ${name}` }).click();
    await expect(page.getByRole("heading", { name: "Test Runner" })).toBeVisible();
    await expect(page.getByLabel("Test name")).toHaveValue(name);
    await expect(page.getByLabel("Instructions")).toHaveValue("Go to Login.");
    await page.getByLabel("Test name").fill(`${name} updated`);
    await page.getByLabel("Instructions").fill("Go to Projects.");
    await page.getByRole("button", { name: "Save changes" }).click();
    await expect(page.getByText("Test updated in the library.")).toBeVisible();
    const tests = await (await request.get("/tests")).json();
    expect(tests.filter((item) => item.id === created.id)).toHaveLength(1);
    expect(tests.find((item) => item.id === created.id)).toMatchObject({ name: `${name} updated`, instruction: "Go to Projects." });
    await page.getByRole("button", { name: `Edit ${name} updated` }).click();
    await page.getByLabel("Test name").fill("Unsaved name");
    await page.getByRole("button", { name: "Cancel editing" }).click();
    expect((await (await request.get("/tests")).json()).find((item) => item.id === created.id).name).toBe(`${name} updated`);
  } finally {
    await request.delete(`/tests/${created.id}`);
  }
});

test("editing a visual test resets its baseline when the scenario changes", async ({ request }) => {
  const targetUrl = "http://127.0.0.1:5173/";
  const instruction = "Check that page title contains Demo Target App.";
  const createdResponse = await request.post("/tests", {
    data: { name: `Edited visual ${Date.now()}`, instruction, targetUrl, visual: true },
  });
  expect(createdResponse.ok()).toBeTruthy();
  const created = await createdResponse.json();
  try {
    const first = await request.post("/run-instruction", { data: { instruction, targetUrl, visualTestId: created.id } });
    expect((await first.json()).visual.status).toBe("baseline_created");
    const newInstruction = `${instruction}\nCheck that page title contains Demo.`;
    const update = await request.put(`/tests/${created.id}`, { data: { ...created, instruction: newInstruction } });
    expect(update.ok()).toBeTruthy();
    const second = await request.post("/run-instruction", { data: { instruction: newInstruction, targetUrl, visualTestId: created.id } });
    expect((await second.json()).visual.status).toBe("baseline_created");
  } finally {
    await request.delete(`/tests/${created.id}`);
  }
});
