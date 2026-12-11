import { createServer } from "node:http";
import { expect, test } from "@playwright/test";

test("a generated finding instruction fails before a fix and passes afterward", async ({ request }) => {
  let hasTitle = false;
  const site = createServer((incoming, outgoing) => {
    outgoing.setHeader("content-type", "text/html");
    outgoing.end(`<html><head>${hasTitle ? "<title>Fixed page</title>" : ""}</head><body><h1>Example</h1></body></html>`);
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));
  const targetUrl = `http://127.0.0.1:${site.address().port}/`;
  try {
    const scan = await request.post("/analyze-site", { data: { targetUrl } });
    expect(scan.ok()).toBeTruthy();
    const issue = (await scan.json()).issues.find((item) => item.rule === "missing_title");
    expect(issue.suite.cases).toHaveLength(1);
    const instruction = issue.suite.cases[0].steps.join("\n");
    expect(instruction).toBe("Check that this page has a document title.");

    const before = await request.post("/run-instruction", { data: { targetUrl, instruction } });
    expect(before.ok()).toBeTruthy();
    const failedRun = await before.json();
    expect(failedRun.status).toBe("failed");
    expect(failedRun.steps.at(-1)).toMatchObject({ status: "failed", name: "Check that this page has a document title" });
    expect(failedRun.errorMessage).toContain("matching finding(s) remain");

    hasTitle = true;
    const after = await request.post("/run-instruction", { data: { targetUrl, instruction } });
    expect(after.ok()).toBeTruthy();
    const passedRun = await after.json();
    expect(passedRun.status).toBe("passed");
    expect(passedRun.steps.at(-1)).toMatchObject({ status: "passed", toolId: "seo_metadata_checker" });
    expect(passedRun.steps.at(-1).scanId).toBeTruthy();
  } finally {
    await new Promise((resolve) => site.close(resolve));
  }
});

test("an image-alt recheck stays on its target page and returns actionable evidence", async ({ request }) => {
  let targetHasMissingAlt = false;
  const site = createServer((incoming, outgoing) => {
    outgoing.setHeader("content-type", "text/html");
    if (incoming.url === "/other") {
      outgoing.end('<html lang="en"><head><title>Other</title></head><body><img src="/photo.png"></body></html>');
      return;
    }
    outgoing.end(`<html lang="en"><head><title>Resources</title></head><body><a href="/other">Other</a>${targetHasMissingAlt ? '<img src="/photo.png">' : ""}</body></html>`);
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));
  const targetUrl = `http://127.0.0.1:${site.address().port}/e-resources`;
  const instruction = "Check that every image has alternative text.";
  try {
    const clean = await (await request.post("/run-instruction", { data: { targetUrl, instruction } })).json();
    expect(clean.status, clean.errorMessage).toBe("passed");
    expect(clean.steps[0].pagesChecked).toBe(1);

    targetHasMissingAlt = true;
    const failed = await (await request.post("/run-instruction", { data: { targetUrl, instruction } })).json();
    expect(failed.status).toBe("failed");
    expect(failed.steps[0].finding).toMatchObject({ rule: "axe:image-alt", url: targetUrl });
    expect(failed.steps[0].finding.evidence).toContain("img");
    expect(failed.rootCause.title).toBe("Finding still present");
    expect(failed.rootCause.expectedResult).toContain("alternative text");
  } finally {
    await new Promise((resolve) => site.close(resolve));
  }
});
