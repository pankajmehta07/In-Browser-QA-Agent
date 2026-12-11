import assert from "node:assert/strict";
import test from "node:test";
import { chromium } from "@playwright/test";
import { resolveButton } from "../src/resolver.js";

test("Submit resolves only a unique visible form submit control", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<div role="dialog"><form><button type="button">Cancel</button><button type="submit">Create Project</button></form></div>');
    const resolved = await resolveButton(page, "Submit");
    assert.equal(resolved.resolutionStrategy, "unique_form_submit");
    assert.equal(await resolved.locator.innerText(), "Create Project");
  } finally {
    await browser.close();
  }
});

test("Create New Project resolves the unique Create Project button", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<button type="button">Create Project</button><button type="button">Create Task</button>');
    const resolved = await resolveButton(page, "Create New Project");
    assert.equal(resolved.resolutionStrategy, "accessibility_text_similarity");
    assert.equal(await resolved.locator.innerText(), "Create Project");

    await page.setContent('<button type="button">Create Project</button><button type="button">Create Project</button>');
    const ambiguous = await resolveButton(page, "Create New Project");
    assert.equal(ambiguous.locator, null);
  } finally {
    await browser.close();
  }
});

test("Save uses the unique safe submit control in the active form", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<div role="dialog"><form><label>Project Name<input value="Rudra"></label><button type="button">Cancel</button><button type="submit">Create Project</button></form></div>');
    await page.getByLabel("Project Name").focus();
    const resolved = await resolveButton(page, "Save");
    assert.equal(resolved.resolutionStrategy, "unique_form_submit");
    assert.equal(await resolved.locator.innerText(), "Create Project");

    await page.setContent('<form><label>Name<input></label><button type="submit">Save Changes</button></form>');
    await page.getByLabel("Name").focus();
    const inline = await resolveButton(page, "Save");
    assert.equal(inline.resolutionStrategy, "unique_form_submit");
    assert.equal(await inline.locator.innerText(), "Save Changes");
  } finally {
    await browser.close();
  }
});

test("generic Save or Submit never guesses between buttons or triggers a destructive submit", async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const page = await browser.newPage();
    await page.setContent('<div role="dialog"><form><button type="submit">Create Draft</button><button type="submit">Create Project</button></form></div>');
    assert.equal((await resolveButton(page, "Save")).locator, null);

    await page.setContent('<div role="dialog"><form><button type="submit">Delete Project</button></form></div>');
    assert.equal((await resolveButton(page, "Save")).locator, null);
    assert.equal((await resolveButton(page, "Submit")).locator, null);
  } finally {
    await browser.close();
  }
});
