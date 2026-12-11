import assert from "node:assert/strict";
import { createServer } from "node:http";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import { chromium } from "@playwright/test";
import { authProfilePaths, getReadyAuthProfile, markAuthProfileReady, saveAuthCookies } from "../src/authProfile.js";
import { parseInstruction } from "../src/parser.js";
import { runStructuredTest } from "../src/runner.js";

test("saved profiles are scoped to an exact website origin", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "qa-auth-test-"));
  try {
    const first = "https://www.example.com/course";
    const second = "https://other.example.com/";
    const paths = authProfilePaths(first, root);
    assert.notEqual(paths.directory, authProfilePaths(second, root).directory);
    assert.equal(await getReadyAuthProfile(first, root), null);

    await fs.mkdir(paths.directory, { recursive: true });
    await markAuthProfileReady(first, "chromium", root);
    assert.equal((await getReadyAuthProfile(first, root)).origin, "https://www.example.com");
    assert.equal(await getReadyAuthProfile(second, root), null);
  } finally {
    assert.equal(path.dirname(root), os.tmpdir());
    await fs.rm(root, { recursive: true, force: true });
  }
});

test("a signed-in browser profile survives closing and reopening Chromium", async () => {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), "qa-auth-test-"));
  const site = createServer((request, response) => {
    response.setHeader("Content-Type", "text/html");
    if (request.headers.cookie?.includes("session=ready")) {
      response.end("<!doctype html><title>Test account</title><h1>Dashboard</h1>");
    } else {
      response.end(`<!doctype html><title>Sign in</title>
        <button onclick="document.cookie='session=ready; path=/'; location.reload()">Sign in</button>`);
    }
  });
  await new Promise((resolve) => site.listen(0, "127.0.0.1", resolve));

  try {
    const targetUrl = `http://127.0.0.1:${site.address().port}/`;
    const paths = authProfilePaths(targetUrl, root);
    await fs.mkdir(paths.directory, { recursive: true });
    const context = await chromium.launchPersistentContext(paths.directory, { headless: true });
    try {
      const page = context.pages()[0] || await context.newPage();
      await page.goto(targetUrl);
      await page.getByRole("button", { name: "Sign in" }).click();
      await page.getByRole("heading", { name: "Dashboard" }).waitFor();
      await saveAuthCookies(context, targetUrl, root);
    } finally {
      await context.close();
    }

    await markAuthProfileReady(targetUrl, "chromium", root);
    const result = await runStructuredTest(
      parseInstruction("Check that Dashboard is visible."),
      { targetUrl, useSavedSession: true, authRoot: root },
    );
    assert.equal(result.status, "passed", result.errorMessage);
    assert.equal(result.usedSavedSession, true);
  } finally {
    await new Promise((resolve) => site.close(resolve));
    assert.equal(path.dirname(root), os.tmpdir());
    await fs.rm(root, { recursive: true, force: true });
  }
});
